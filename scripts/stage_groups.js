'use strict';

// Designer-supplied instance groups are presentation hints. Source cards and
// all simulation directives still come from the canonical, complete NET.
async function drawDeclaredStages(net, original, core, renderLocal, parseAsc, rotatedBody, estimateTextBox) {
  const groups = [], member = new Map();
  for (const line of net.split(/\r?\n/)) {
    if (!/^\s*\*\s*@stage\b/i.test(line)) continue;
    const hint = line.match(/^\s*\*\s*@stage\s+([^:\r\n]+):\s*(\S.*?)\s*$/i);
    if (!hint || !/^[\x20-\x7e]+$/.test(hint[1])) throw Error('Use * @stage ASCII title: R1 C1 ...');
    const group = { title: hint[1].trim(), names: hint[2].trim().split(/\s+/), cards: [] };
    for (const n of group.names) {
      const key = n.toLowerCase();
      if (member.has(key)) throw Error('Duplicate stage assignment: '+n);
      member.set(key,group);
    }
    groups.push(group);
  }
  if (groups.length < 2) throw Error('A stage plan needs at least two groups');
  const { comps } = core.parseNetlist(net);
  const names = new Set(comps.map(c => c.name.toLowerCase()));
  if (member.size !== names.size || [...names].some(n => !member.has(n))) {
    throw Error('Stage annotations must cover every top-level instance exactly once');
  }
  let depth = 0;
  for (const card of net.replace(/\r?\n[ \t]*\+/g,' ').split(/\r?\n/)) {
    const token = card.trim().split(/\s+/,1)[0].toLowerCase();
    if (token === '.subckt') depth++;
    if (!depth && member.has(token)) member.get(token).cards.push(card);
    if (token === '.ends') depth--;
  }
  const content = [], stages = [];
  const snap = n => Math.ceil(n/16)*16;
  let cursor = 32, bottom = 0;
  for (const group of groups) {
    if (group.cards.length !== group.names.length) throw Error('Ambiguous instance cards in '+group.title);
    const result = await renderLocal(['* Functional stage',...group.cards,'.end',''].join('\n'));
    if (result.status !== 'PASS') throw Error('No verified layout for stage '+group.title);
    const drawing = parseAsc(result.asc);
    const boxes = drawing.syms.flatMap(s => [rotatedBody(s,core),
      ...['name','value'].map(k => estimateTextBox(s,k,core)?.bounds)].filter(Boolean));
    for (const [x,y,u,v] of drawing.wires) boxes.push([Math.min(x,u),Math.min(y,v),Math.max(x,u),Math.max(y,v)]);
    for (const f of drawing.flags) {
      const pad = Math.max(32,f.name.length*12);
      boxes.push([f.x-pad,f.y-pad,f.x+pad,f.y+32]);
    }
    const left = Math.min(...boxes.map(b => b[0])), top = Math.min(...boxes.map(b => b[1]));
    const right = Math.max(...boxes.map(b => b[2])), low = Math.max(...boxes.map(b => b[3]));
    const dx = snap(cursor-left), dy = snap(144-top);
    stages.push({ title: group.title, instances: group.names, left: left+dx, right: right+dx });
    content.push(`TEXT ${cursor} 48 Left 2 ;${group.title}`);
    for (const line of result.asc.split(/\r?\n/)) {
      const t = line.split(/\s+/);
      switch (t[0]) {
        case 'WIRE':
          content.push(`WIRE ${+t[1]+dx} ${+t[2]+dy} ${+t[3]+dx} ${+t[4]+dy}`); break;
        case 'FLAG':
          content.push(`FLAG ${+t[1]+dx} ${+t[2]+dy} ${t[3]}`); break;
        case 'SYMBOL':
          content.push(`SYMBOL ${t[1]} ${+t[2]+dx} ${+t[3]+dy} ${t[4]}`); break;
        case 'WINDOW': case 'SYMATTR': content.push(line); break;
      }
    }
    bottom = Math.max(bottom,dy+low);
    cursor = snap(Math.max(right+dx,cursor+group.title.length*16)+128);
  }
  const directives = original.split(/\r?\n/).filter(l => /^TEXT .*?!/.test(l));
  const y = snap(bottom+96);
  directives.forEach((line,i) => content.push(line.replace(/^TEXT -?\d+ -?\d+ /,`TEXT 32 ${y+i*32} `)));
  return { asc: ['Version 4',`SHEET 1 ${cursor} ${y+directives.length*32+64}`,...content,''].join('\n'), stages };
}

module.exports = { drawDeclaredStages };
