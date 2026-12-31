const form = document.querySelector('#uploads');
async function digest(blob) {
  const hash = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer());
  return Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2,'0')).join('');
}
async function upload(file) {
  const line = document.createElement('li');
  const bar = document.createElement('progress');
  bar.setAttribute('aria-label',file.name);
  bar.max = file.size || 1;
  bar.value = 0;
  line.append(file.name,' ',bar);
  document.querySelector('#results').append(line);
  try {
    if(file.size > Number(form.dataset.limit)) throw Error('Too large');
    const checksum = await digest(file);
    async function send(extra) {
      const body = new FormData(form);
      for(const [k,v] of Object.entries({name:file.name,size:file.size,digest:checksum,...extra})) body.set(k,v);
      const response = await fetch(location.pathname,{method:'POST',body,redirect:'error'});
      if(!response.ok) throw Error('Upload paused ('+response.status+')');
      return response.json();
    }
    let status = await send({});
    if(!status.revision) {
      const chunk = Number(form.dataset.chunk);
      const received = new Map(status.received);
      for(let part=0;part<status.count;part++) {
        const block = file.slice(part*chunk,(part+1)*chunk);
        const checksum = await digest(block);
        if(received.has(part) && received.get(part)!==checksum) throw Error('Part mismatch');
        if(!received.has(part)) await send({part,block,checksum});
        bar.value += block.size;
      }
      status = await send({finish:1});
    }
    bar.value = bar.max;
    line.append(' Revision '+status.revision);
  } catch(error) { line.append(' '+error.message); }
}
form.onsubmit = async event => {
  event.preventDefault();
  const button = form.querySelector('button');
  button.disabled = true;
  try {
    for(const file of Array.from(form.querySelector('[type=file]').files)) await upload(file);
  } finally { button.disabled = false; }
};
