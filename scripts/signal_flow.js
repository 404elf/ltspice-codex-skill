'use strict';

// Match electrical roles, not reference designators, comments or component values.
function recognizeSignalPath(netText, core) {
  const { comps } = core.parseNetlist(netText);
  const other = (c, n) => c.nets[0] === n ? c.nets[1] : c.nets[0];
  const incident = new Map();
  for (const c of comps) for (const net of new Set(c.nets)) {
    if (!incident.has(net)) incident.set(net,[]);
    incident.get(net).push(c);
  }
  const parts = (sym, a, b) => (incident.get(a) || []).filter(c => c.sym === sym
    && (b === undefined || other(c, a) === b));
  const one = items => items.length === 1 ? items[0] : null;
  const res = (a, b) => one(parts('res', a, b));
  const cap = (a, b) => one(parts('cap', a, b));
  const amps = comps.filter(c => {
    const pins = core.SYMBOLS[c.sym]?.pins;
    // The emitter uses the LTspice five-pin, right-facing op-amp footprint.
    // Restrict the model family as comparators can have the same footprint.
    if (!/^OpAmps\\/i.test(c.sym) || pins?.length !== 5) return false;
    const [x, y] = pins[4];
    return pins.every(([px, py], i) => px-x === [-64,-64,-32,-32,0][i]
      && py-y === [16,-16,-32,32,0][i]);
  });
  if (!amps.length) return null;
  const inputs = amps.map(op => ({ op, pos: op.nets[0], neg: op.nets[1], out: op.nets[4] }));
  const used = new Set();
  function claim(...devices) {
    for (const device of devices) {
      if (!device || used.has(device)) return false;
      used.add(device);
    }
    return true;
  }

  let ina = null;
  for (const diff of inputs) {
    const feed = res(diff.out, diff.neg), shunt = res(diff.pos, '0');
    if (!feed || !shunt) continue;
    function arm(node) {
      return one(inputs.filter(a => a !== diff).map(a => ({
        ...a, feedback: res(a.out, a.neg), coupling: res(a.out, node),
      })).filter(a => a.feedback && a.coupling));
    }
    const upper = arm(diff.pos), lower = arm(diff.neg);
    if (!upper || !lower || upper.op === lower.op) continue;
    const gain = res(upper.neg, lower.neg);
    if (!gain) continue;
    if (ina || !claim(diff.op, feed, shunt, gain, upper.op, lower.op, upper.feedback,
      lower.feedback, upper.coupling, lower.coupling)) return null;
    ina = { upper, lower, gain, diff, feed, shunt };
  }

  const filters = [];
  for (const amp of inputs.filter(a => !used.has(a.op))) {
    const { pos, neg, out } = amp;
    const shunt = cap(pos, '0');
    const r2 = one(parts('res', pos));
    if (!shunt || !r2) return null;
    const mid = other(r2, pos), feedbackCap = cap(mid, out);
    const r1 = one(parts('res', mid).filter(c => c !== r2));
    if (!r1 || !claim(amp.op, r1, r2, feedbackCap, shunt)) return null;
    const feed = neg === out ? null : res(neg, out);
    const groundLeg = neg === out ? null : res(neg, '0');
    if (neg !== out && !claim(feed, groundLeg)) return null;
    filters.push({ ...amp, r1, r2, mid, input: other(r1, mid), feedbackCap, shunt, feed, groundLeg });
  }
  const ordered = [];
  let next = ina ? ina.diff.out : one(filters.filter(f => !filters.some(g => g.out === f.input)))?.input;
  while (ordered.length < filters.length) {
    const f = one(filters.filter(f => f.input === next));
    if (!f || ordered.includes(f)) return null;
    ordered.push(f);
    next = f.out;
  }
  const sources = comps.filter(c => ['voltage','current'].includes(c.sym) && c.nets.includes('0'));
  const load = one(parts('res', next, '0').filter(c => !used.has(c)));
  if (load) used.add(load);
  sources.forEach(c => used.add(c));
  if (used.size !== comps.length) return null;
  return { ina, filters: ordered, sources, load, output: next, comps };
}

// Positions below are LTspice grid coordinates. Every wire ends at the actual
// symbol pin, and every branch meets at an explicit wire endpoint.
function drawSignalPath(plan, original, core) {
  const attributes = new Map();
  for (const block of original.matchAll(/^SYMBOL [^\r\n]+\r?\n((?:(?:SYMATTR|WINDOW) [^\r\n]+\r?\n)+)/gm)) {
    const lines = block[1].trimEnd().split(/\r?\n/).filter(l => l.startsWith('SYMATTR '));
    const name = lines.find(l => l.startsWith('SYMATTR InstName '))?.replace(/^SYMATTR InstName /,'');
    if (name) attributes.set(name, lines);
  }
  const symbols = [], wires = [], flags = [], placements = [], headings = [];
  // Use the same rail label convention as Weave's netlist verifier.
  const classes = core.classifyNets(plan.comps);
  function label(p, net) {
    const name = classes.get(net) === 'rail' ? core.railLabel(net, plan.comps) : net;
    flags.push(`FLAG ${p[0]} ${p[1]} ${name}`);
  }
  function wire(...points) {
    for (let i = 1; i < points.length; i++) {
      const a = points[i-1], b = points[i];
      if (a[0] !== b[0] && a[1] !== b[1]) throw Error('non-orthogonal stage wire');
      if (a[0] !== b[0] || a[1] !== b[1]) wires.push('WIRE '+[...a,...b].join(' '));
    }
  }
  function symbol(c, rot, index, at) {
    const s = core.SYMBOLS[c.sym], pins = s.pins.map(p => core.rot(p, rot));
    const x = at[0]-pins[index][0], y = at[1]-pins[index][1];
    const attrs = attributes.get(c.name);
    if (!attrs) throw Error('Missing native symbol attributes for '+c.name);
    symbols.push(`SYMBOL ${c.sym} ${x} ${y} ${rot}`);
    if (['R90','R270'].includes(rot)) {
      const [left, top, right, bottom] = s.bbox;
      const mid = Math.round((top+bottom)/16)*8;
      const forward = rot === 'R270';
      symbols.push(`WINDOW 0 ${forward ? right : left} ${mid} ${forward ? 'VTop' : 'VBottom'} 2`,
        `WINDOW 3 ${forward ? left : right} ${mid} ${forward ? 'VBottom' : 'VTop'} 2`);
    }
    symbols.push(...attrs);
    return pins.map(([px,py]) => [x+px,y+py]);
  }
  function passive(c, from, start, horizontal) {
    const index = c.nets.indexOf(from);
    if (index < 0) throw Error('Invalid stage port on '+c.name);
    const rotation = horizontal ? ['R270','R90'][index] : ['R0','M180'][index];
    return symbol(c,rotation,index,start)[1-index];
  }
  function opamp(amp, x, y, positiveOnTop) {
    const pins = symbol(amp.op, positiveOnTop ? 'M180' : 'R0', 4, [x+64,y]);
    for (const i of [2,3]) {
      const p = pins[i], end = [p[0],p[1]+Math.sign(p[1]-y)*64];
      wire(p,end);
      label(end,amp.op.nets[i]);
    }
    placements.push({ instance: amp.op.name, output: pins[4] });
    return pins;
  }
  function groundLeg(c, net, junction, start) {
    const end = passive(c, net, start, false);
    wire(junction,start);
    const ground = [end[0],end[1]+32];
    wire(end,ground);
    label(ground,'0');
  }
  let port = [32,480];
  if (plan.ina) {
    const { upper, lower, gain, diff, feed, shunt } = plan.ina;
    headings.push([32,'Instrumentation input'],[576,'Difference amplifier']);
    for (const [a,y,direction] of [[upper,240,1],[lower,720,-1]]) {
      const [pos,neg,,,out] = opamp(a,288,y,direction === 1);
      const fy = y+direction*128, input = [32,pos[1]], sum = [160,fy];
      wire(input,pos); label(input,a.pos);
      wire(neg,[160,neg[1]],sum,[256,fy]);
      const far = passive(a.feedback,a.neg,[256,fy],true);
      wire(far,[464,fy],[464,y]);
      wire(out,[464,y],[576,y]);
    }
    const gainEnd = passive(gain,upper.neg,[160,448],false);
    wire([160,368],[160,448]); wire(gainEnd,[160,592]);
    const [pos,neg,,,out] = opamp(diff,864,480,true);
    const p = passive(upper.coupling,upper.out,[576,240],true);
    wire(p,[704,240],[800,240],[800,pos[1]],pos);
    groundLeg(shunt,diff.pos,[704,240],[704,304]);
    const n = passive(lower.coupling,lower.out,[576,720],true);
    wire(n,[800,720],[800,656],[800,neg[1]],neg);
    wire([800,656],[864,656]);
    const far = passive(feed,diff.neg,[864,656],true);
    port = [1040,480];
    wire(far,[1040,656],port); wire(out,port);
  }
  for (const f of plan.filters) {
    const [x,y] = port;
    headings.push([x+64,'Sallen-Key low-pass']);
    if (!plan.ina && f === plan.filters[0]) label(port,f.input);
    wire(port,[x+112,y]);
    const r1 = passive(f.r1,f.input,[x+112,y],true);
    wire(r1,[x+272,y],[x+384,y]);
    const r2 = passive(f.r2,f.mid,[x+384,y],true);
    wire(r2,[x+560,y]);
    const [pos,neg,,,out] = opamp(f,x+752,y+16,true);
    wire([x+560,y],pos);
    groundLeg(f.shunt,f.pos,[x+560,y],[x+560,y+96]);
    const cy = y-192, bus = x+1008, fy = y+240;
    wire([x+272,y],[x+272,cy],[x+480,cy]);
    const ce = passive(f.feedbackCap,f.mid,[x+480,cy],true);
    port = [bus,out[1]];
    wire(ce,[bus,cy],port); wire(out,port);
    wire(neg,[x+688,neg[1]],[x+688,fy]);
    if (f.feed) {
      const junction = [x+688,fy];
      groundLeg(f.groundLeg,f.neg,junction,[junction[0],fy+64]);
      wire(junction,[x+800,fy]);
      const fe = passive(f.feed,f.neg,[x+800,fy],true);
      wire(fe,[bus,fy],port);
    } else wire([x+688,fy],[bus,fy],port);
  }
  const output = [port[0]+160,port[1]];
  wire(port,output); label(output,plan.output);
  if (plan.load) groundLeg(plan.load,plan.output,output,[output[0],output[1]+64]);

  const sourceY = 1152 + 16*plan.filters.length;
  let sx = 96;
  for (const src of plan.sources) {
    const pins = symbol(src,'R0',0,[sx,sourceY]);
    for (const i of [0,1]) {
      const end = [sx,pins[i][1]+(i ? 48 : -48)];
      wire(pins[i],end); label(end,src.nets[i]);
    }
    sx += Math.max(256,Math.ceil((src.value.length*12+128)/16)*16);
  }
  const texts = headings.map(([x,title]) => `TEXT ${x} 64 Left 2 ;${title}`);
  if (plan.sources.length) texts.push(`TEXT 32 ${sourceY-144} Left 2 ;Sources`);
  const bottom = plan.sources.length ? sourceY+192 : 992+16*plan.filters.length;
  const directives = original.split(/\r?\n/).filter(l => /^TEXT .*?!/.test(l))
    .map((line,i) => line.replace(/^TEXT -?\d+ -?\d+ /,`TEXT 32 ${bottom+32*i} `));
  const width = Math.max(output[0]+160,sx+160);
  return { asc: ['Version 4',`SHEET 1 ${width} ${bottom+32*directives.length+64}`,
    ...wires,...flags,...symbols,...texts,...directives,''].join('\n'), placements };
}

module.exports = { recognizeSignalPath, drawSignalPath };
