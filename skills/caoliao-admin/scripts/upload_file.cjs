// 常用：node upload_file.cjs --batch <upload.batch_url> --dir <目录>，一次传完整批文件并输出每个 file_key。
// 上传清单只引用本地文件和原始 MCP 凭证文件；不调用 MCP、不申请新凭证。
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const io = require('./transfer.cjs');

async function upload(file, ticket, send = io.transfer) {
  const result = {ok: false, state: 'not_sent', needs_status_query: true, next_action: 'assets_get_upload'};
  let started = false;
  try {
    ticket = io.unwrap(ticket);
    if (!ticket || typeof ticket.file_key !== 'string' || !/^free\/[A-Za-z0-9_./-]+$/.test(ticket.file_key) || ticket.file_key.includes('..')) throw new Error('invalid_file_key');
    result.file_key = ticket.file_key;
    if (ticket.state === 'temporary_available') return {...result, ok: true, state: 'already_available'};
    if (ticket.state !== 'uploading' || !Number.isFinite(ticket.upload_expires_at) || ticket.upload_expires_at <= Date.now() / 1000) throw new Error('ticket_unavailable_or_expired');
    const d = ticket.upload;
    if (!d || d.method !== 'PUT' || !d.headers || typeof d.headers !== 'object') throw new Error('invalid_descriptor');
    const normalized = {};
    for (const [name, value] of Object.entries(d.headers)) {
      const key = name.toLowerCase();
      if (!/^[A-Za-z0-9-]+$/.test(name) || typeof value !== 'string' || /[^\x20-\x7e]/.test(value) || key in normalized || ['authorization','proxy-authorization','cookie','host','transfer-encoding'].includes(key)) throw new Error('invalid_headers');
      normalized[key] = value;
    }
    if (!normalized['content-type'] || (ticket.mime_type && ticket.mime_type !== normalized['content-type'])) throw new Error('mime_mismatch');
    io.options(d.url, 'PUT', d.headers);
    const size = fs.statSync(file).size;
    // 视频最大 1 GiB（其他文件 20 MiB 由服务端限制）；按文件流发送，不整块读进内存。
    if (size <= 0 || size > 1024 * 1024 * 1024 || normalized['content-length'] !== String(size) || (ticket.size !== undefined && ticket.size !== size)) throw new Error('size_mismatch');
    started = true;
    const stream = fs.createReadStream(file);
    // 读文件出错由发送方按传输失败处理；这里只避免未监听的错误事件，发送结束后关闭文件。
    stream.on('error', () => {});
    try { await send(d.url, 'PUT', d.headers, stream, 1024 * 1024); } finally { stream.destroy(); }
    return {...result, ok: true, state: 'bytes_sent_pending_verification'};
  } catch (e) {
    const safe = /^(invalid_[a-z_]+|ticket_unavailable_or_expired|mime_mismatch|size_mismatch|storage_http_\d+|transport_failed|transport_timeout|response_too_large)$/;
    return {...result, state: started ? 'upload_outcome_unknown' : 'not_sent', error_code: safe.test(e.message) ? e.message : 'local_input_unavailable'};
  }
}
// 整批上传：--batch <upload.batch_url> --dir <目录>，按 file_name 在目录里找本地文件，同时最多 4 个。
async function batch(batchUrl, dir, send = io.transfer) {
  if (new URL(batchUrl).search) throw new Error('invalid_arguments');
  const listing = JSON.parse((await send(batchUrl, 'GET', {Accept: 'application/json'}, undefined, 4 * 1024 * 1024)).toString('utf8'));
  const files = listing && listing.files;
  if (!Array.isArray(files) || !files.length || files.length > 100) throw new Error('invalid_batch');
  const started = Date.now();
  const items = await io.pool(files, async f => {
    const base = {file_name: f && f.file_name, file_key: f && f.file_key};
    if (!f || typeof f.file_name !== 'string' || !f.file_name || /[\\/]/.test(f.file_name) || f.file_name === '.' || f.file_name === '..') {
      return {...base, ok: false, state: 'not_sent', error_code: 'invalid_batch'};
    }
    const ticket = {file_key: f.file_key, state: 'uploading', upload_expires_at: f.upload_expires_at || Date.now() / 1000 + 60,
      upload: {method: 'PUT', url: f.url, headers: f.headers}};
    if (Number.isInteger(f.size)) ticket.size = f.size;
    const r = await upload(path.resolve(dir, f.file_name), ticket, send);
    const entry = {...base, ok: r.ok, state: r.ok ? 'uploaded' : r.state};
    if (r.error_code) entry.error_code = r.error_code;
    return entry;
  });
  const ok = items.every(x => x.ok);
  return {ok, items, elapsed_ms: Date.now() - started,
    next_action: ok ? 'use each file_key directly when creating codes' : 're-run for failed items; query assets_get_upload only when state is upload_outcome_unknown'};
}
async function main(argv) {
  const a = io.args(argv);
  if (a.batch) {
    if (a.file || a.descriptor || a.manifest) throw new Error('invalid_arguments');
    const result = await batch(a.batch, a.dir || process.cwd());
    console.log(JSON.stringify(result));
    return result.ok ? 0 : 1;
  }
  let items, base;
  if (a.manifest && !a.file && !a.descriptor) {
    items = io.readJson(a.manifest); base = path.dirname(path.resolve(a.manifest));
  } else if (a.file && a.descriptor && !a.manifest) {
    items = [{item_key: 'file', file: a.file, descriptor: a.descriptor}]; base = process.cwd();
  } else throw new Error('invalid_arguments');
  if (!Array.isArray(items) || !items.length || items.length > 100 || new Set(items.map(x => x.item_key)).size !== items.length) throw new Error('invalid_manifest');
  const started = Date.now();
  const results = await io.pool(items, async item => {
    try {
      if (typeof item.item_key !== 'string' || !item.item_key) throw new Error();
      return {item_key: item.item_key, ...await upload(path.resolve(base, item.file), io.readJson(path.resolve(base, item.descriptor)))};
    } catch (_) { return {item_key: item.item_key, ok: false, state: 'not_sent', error_code: 'local_input_unavailable'}; }
  });
  console.log(JSON.stringify({items: results, elapsed_ms: Date.now() - started}));
  return results.every(x => x.ok) ? 0 : 1;
}
if (require.main === module) main(process.argv.slice(2)).then(code => {process.exitCode = code;}).catch(() => {console.log(JSON.stringify({ok:false,error_code:'invalid_local_input'}));process.exitCode=1;});
module.exports = {upload, batch, main};
