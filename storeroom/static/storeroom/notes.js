// One active editor per storage key. Supply a transport scoped by the host.
globalThis.storeroomNotes = function (form, storage, key, send, chunk = 1024) {
  if (!Number.isSafeInteger(chunk) || chunk < 1) throw Error('Invalid chunk');
  const status = form.querySelector('[role=status]');
  const progress = form.querySelector('progress');
  const preview = form.querySelector('pre');
  const controls = form.elements;
  const encoder = new TextEncoder();
  const read = () => JSON.parse(storage.getItem(key) || '[]');
  const save = queue => storage.setItem(key, JSON.stringify(queue));
  let busy = false;

  function report(state, offset = 0, size = 0, revision) {
    progress.max = size || 1;
    progress.value = state === 'Published' ? progress.max : offset;
    status.textContent = state + (revision ? ' revision ' + revision : '') +
      ' · ' + offset + '/' + size + ' bytes · queued ' + read().length;
    form.dispatchEvent(new CustomEvent('storeroom-progress', {
      bubbles: true, detail: {state, offset, size, revision}
    }));
  }

  async function flush() {
    const queue = read();
    while (queue.length) {
      const {intent, text} = queue[0];
      preview.textContent = text;
      const bytes = encoder.encode(text);
      const {size, expected} = intent;
      if (bytes.length !== size) throw Error('Invalid queue');
      const exchange = async (operation, extra = {}) => {
        const reply = await send({intent, operation, ...extra});
        if (reply.error) {
          report(reply.error === 'conflict' ? 'Conflict. Review before replacing' :
            'Refused. Check access and quota');
          return null;
        }
        return reply;
      };
      let reply = await exchange('resume');
      if (!reply) return;
      let offset = reply.offset;
      if (!Number.isSafeInteger(offset) || offset < 0 || offset > size)
        throw Error('Invalid offset');
      report('Resumed', offset, size);
      while (offset < size) {
        const block = Array.from(bytes.slice(offset, offset + chunk));
        reply = await exchange('append', {offset, block});
        if (!reply) return;
        offset += block.length;
        if (reply.offset !== offset) throw Error('Missing acknowledgement');
        report('Sending', offset, size);
      }
      if (!reply.revision) reply = await exchange('finish');
      if (!reply) return;
      if (reply.revision !== expected + 1 || reply.offset !== size)
        throw Error('Invalid receipt');
      queue.shift();
      save(queue);
      report('Published', size, size, reply.revision);
    }
  }

  form.onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    busy = true;
    form.setAttribute('aria-busy', 'true');
    try {
      const queue = read();
      const action = event.submitter?.value;
      if (action === 'discard') {
        if (!queue.length) return report('Queue empty');
        const result = await send({intent: queue[0].intent, operation: 'discard'});
        if (result.error) return report('Cannot discard. Check receipt or access');
        queue.shift();
        save(queue);
        return report('Discarded');
      }
      if (action === 'queue') {
        const text = controls.note.value;
        const expected = controls.base.valueAsNumber;
        const bytes = encoder.encode(text);
        if (!Number.isSafeInteger(expected) || expected < 0 || bytes.length > 4096 ||
            queue.length >= 16) return report('Check revision, note size and queue limit');
        const hash = await crypto.subtle.digest('SHA-256', bytes);
        const digest = Array.from(new Uint8Array(hash), x => x.toString(16).padStart(2,'0')).join('');
        queue.push({intent: {request: crypto.randomUUID(), expected, size: bytes.length, digest}, text});
        save(queue);
        report('Queued', 0, bytes.length);
      }
      if (!queue.length) return report('Queue empty');
      await flush();
    } catch {
      form.dispatchEvent(new CustomEvent('storeroom-progress', {bubbles: true, detail: {state: 'Paused'}}));
      status.textContent = 'Paused. Check local storage and connection, then retry.';
    } finally {
      busy = false;
      form.setAttribute('aria-busy', 'false');
    }
  };
  report('Ready');
  return text => { preview.textContent = text; };
};
