// Render all citation clusters in one CSL session, including retroactive updates.
'use strict';
const fs = require('fs');
const path = require('path');
const CSL = require('../vendor/citeproc.js');
const assets = path.join(__dirname, '..', 'styles');
const read = file => fs.readFileSync(file, 'utf8');
const request = JSON.parse(read(process.argv[2]));
const bilingual = !request.stylePath && request.style === 'gb2015-bilingual';
let xml = read(request.stylePath || path.join(assets, (bilingual ? 'gb2015' : request.style) + '.csl'));
if (bilingual) {
  // The upstream stylesheet includes this optional CSL-M layout in a comment.
  const english = /<!--\s*(<layout suffix="\." locale="en">[^\n]+<\/layout>)\s*-->/;
  if (!english.test(xml)) throw Error('Bundled GB/T layout changed; check the bilingual option');
  xml = xml.replace(english, '$1');
}
const items = new Map(request.items.map(item => [item.id, item]));
const sys = {
  retrieveItem: id => items.get(id),
  retrieveLocale: lang => read(path.join(assets, /^zh/i.test(lang) ? 'locales-zh-CN.xml' : 'locales-en-US.xml'))
};
CSL.debug = msg => process.stderr.write(String(msg) + '\n');
const clusters = request.groups.map((group, index) => ({
  citationID: 'c' + index,
  citationItems: group,
  properties: {noteIndex: 0}
}));
const processor = new CSL.Engine(sys, xml);
processor.setOutputFormat('html');
const previous = [];
const marks = [];
for (const cluster of clusters) {
  const result = processor.processCitationCluster(cluster, previous, []);
  for (const [index, text] of result[1]) marks[index] = text;
  previous.push([cluster.citationID, 0]);
}
const bib = previous.length ? processor.makeBibliography() : null;
if (previous.length && !bib) throw Error('Selected CSL style has no bibliography');
const entries = bib ? bib[1].map((html, i) => ({keys: bib[0].entry_ids[i], html})) : [];
process.stdout.write(JSON.stringify({marks, entries}));
