// common.js
// Shared utilities: IndexedDB helpers, CSV parser, timestamp parsing & file search
// Include this in every page: <script src="common.js"></script>

const DB_NAME = 'vesperAppDB';
const STORE_NAME = 'handles';

function openDB() {
  return new Promise((res, rej) => {
    const req = indexedDB.open(DB_NAME, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE_NAME);
    req.onsuccess = () => res(req.result);
    req.onerror = () => rej(req.error);
  });
}
async function idbPut(key, value) {
  const db = await openDB();
  return new Promise((res, rej) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    tx.objectStore(STORE_NAME).put(value, key);
    tx.oncomplete = () => res();
    tx.onerror = () => rej(tx.error);
  });
}
async function idbGet(key) {
  const db = await openDB();
  return new Promise((res, rej) => {
    const tx = db.transaction(STORE_NAME, 'readonly');
    const r = tx.objectStore(STORE_NAME).get(key);
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
async function idbDelete(key) {
  const db = await openDB();
  return new Promise((res, rej) => {
    const tx = db.transaction(STORE_NAME, 'readwrite');
    tx.objectStore(STORE_NAME).delete(key);
    tx.oncomplete = () => res();
    tx.onerror = () => rej(tx.error);
  });
}

// CSV parser (handles quoted values)
function parseCSV(text) {
  const rows = [];
  let cur = '', row = [], inQuote = false;
  for (let i=0;i<text.length;i++) {
    const ch = text[i], nxt = text[i+1];
    if (ch === '"') {
      if (inQuote && nxt === '"') {cur += '"'; i++; continue;}
      inQuote = !inQuote;
      continue;
    }
    if (!inQuote && (ch === ',' || ch === '\n' || ch === '\r')) {
      if (ch === '\r') continue;
      row.push(cur);
      cur = '';
      if (ch === '\n') { rows.push(row); row = [];}
      continue;
    }
    cur += ch;
  }
  if (cur !== '' || row.length>0) { row.push(cur); rows.push(row); }
  return rows;
}

function escapeHtml(s='') {
  return String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;');
}

function parseOffsetToSeconds(s) {
  if (!s) return 0;
  s = s.trim();
  const parts = s.split(':').map(x=>parseInt(x,10)||0);
  if (parts.length===1) return parts[0];
  if (parts.length===2) return parts[0]*60 + parts[1];
  if (parts.length===3) return parts[0]*3600 + parts[1]*60 + parts[2];
  return 0;
}

function parseFilenameToDate(filename) {
  try {
    const base = filename.replace(/\.[^.]+$/, '');
    let m = base.match(/[UM](\d{4})[_-](\d{2})[_-](\d{2})[_-_](\d{2})[_:_](\d{2})[_:_](\d{2})(?:[_-](\d{1,3}))?/);
    if (m) {
      const [_, y, mo, d, hh, mm, ss, ms] = m;
      const msVal = ms ? parseInt(ms.toString().padEnd(3,'0')) : 0;
      return new Date(Date.UTC(+y, +mo-1, +d, +hh, +mm, +ss, msVal));
    }
    m = base.match(/E(\d{4})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{2})-(\d{1,4})/);
    if (m) {
      const [_, y, mo, d, hh, mm, ss, ms] = m;
      const msVal = ms ? parseInt(ms.toString().slice(0,3).padEnd(3,'0')) : 0;
      return new Date(Date.UTC(+y, +mo-1, +d, +hh, +mm, +ss, msVal));
    }
    // fallback
    m = base.match(/(\d{4})[_-](\d{2})[_-](\d{2})[_-_]?(\d{2})?[_:_]?(\d{2})?[_:_]?(\d{2})?/);
    if (m) {
      const [_, y, mo, d, hh='0', mm='0', ss='0'] = m;
      return new Date(Date.UTC(+y, +mo-1, +d, +hh, +mm, +ss, 0));
    }
  } catch(e) { console.warn('parseFilenameToDate', e); }
  return null;
}

function formatDateUTC(d) {
  if (!d) return '';
  return d.toISOString().replace('T',' ').replace('Z',' UTC');
}

/* Find file recursively inside a directory handle */
async function findFileInHandle(rootHandle, filename) {
  if (!rootHandle) return null;
  const stack = [ { handle: rootHandle, path: '' } ];
  while (stack.length) {
    const { handle, path } = stack.pop();
    for await (const [name, entry] of handle.entries()) {
      const p = path ? `${path}/${name}` : name;
      if (entry.kind === 'file' && name === filename) {
        return { fileHandle: entry, relativePath: p };
      } else if (entry.kind === 'directory') {
        stack.push({ handle: entry, path: p });
      }
    }
  }
  return null;
}

/* Try to get stored folder handle from IndexedDB */
async function getStoredDataFolderHandle() {
  try {
    const h = await idbGet('dataFolderHandle');
    return h || null;
  } catch(e) {
    console.warn('getStoredDataFolderHandle', e); return null;
  }
}
