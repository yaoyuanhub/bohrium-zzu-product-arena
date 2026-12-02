// Load the bundled CommonJS source. The three UTF-8 slices concatenate byte-for-byte
// to the upstream npm file; slicing accommodates the per-resource size limit.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const files = ['citeproc-1.src', 'citeproc-2.src', 'citeproc-3.src'];
const code = files.map(name => fs.readFileSync(path.join(__dirname, name), 'utf8')).join('');
const init = vm.compileFunction(code, ['module', 'exports', 'require'], {filename: 'citeproc_commonjs.js'});
init(module, module.exports, require);
