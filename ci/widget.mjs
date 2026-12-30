// Exercise the actual browser module with WebCrypto and a local transport double.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
const files = [new File(['abcde'], 'photo'), new File(['ok'], 'quote')];
const button = {};
const output = [];
const form = {dataset: {chunk: '3', limit: '100'}, querySelector: key => key==='button' ? button : {files}};
globalThis.location = {pathname: '/files/'};
globalThis.document = {
  querySelector: key => key==='#uploads' ? form : {append: row => output.push(row)},
  createElement: () => ({children: [], append(...args) { this.children.push(...args); }, setAttribute() {}})
};
globalThis.FormData = class extends Map { constructor() { super(); } };
const sent = [];
const hash = data => createHash('sha256').update(data).digest('hex');
globalThis.fetch = async (url, {body, method}) => {
  assert.equal(method,'POST');
  assert.equal(url,'/files/');
  const photo = body.get('name')==='photo';
  assert.equal(body.get('digest'), hash(photo?'abcde':'ok'));
  if(body.has('part')) {
    sent.push([body.get('name'),body.get('part')]);
    assert.equal(body.get('checksum'),hash(await body.get('block').text()));
  }
  return {ok:true,json:async()=>body.has('finish') ? {revision:1} :
    {count: photo?2:1,received:photo?[[0,hash('abc')]]:[]}};
};
await import('../storeroom/static/storeroom/files.js');
await form.onsubmit({preventDefault(){}});
assert.deepEqual(sent,[['photo',1],['quote',0]]);
assert.equal(button.disabled,false);
assert.equal(output.length,2);
for(const line of output) assert.equal(line.children.at(-1),' Revision 1');
