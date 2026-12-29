/* Hands files dropped on the home page to the viewer without uploading them.
   The files go into this browser's own IndexedDB (same site, same device), the
   page opens the viewer, and the viewer takes them out and deletes them at once.
   Nothing leaves the computer. Entries older than ten minutes are ignored.
   Works as a classic script (window.CardisHandoff) and as an ES module import. */
(function (root) {
  "use strict";
  var DB = "cardis-handoff", STORE = "files", KEY = "pending", MAX_AGE_MS = 10 * 60 * 1000;
  var OK = /\.(catpart|catproduct|zip)$/i;

  function open() {
    return new Promise(function (resolve, reject) {
      if (!root.indexedDB) { reject(new Error("no IndexedDB")); return; }
      var req = root.indexedDB.open(DB, 1);
      req.onupgradeneeded = function () { req.result.createObjectStore(STORE); };
      req.onsuccess = function () { resolve(req.result); };
      req.onerror = function () { reject(req.error); };
    });
  }
  function tx(mode, fn) {
    return open().then(function (db) {
      return new Promise(function (resolve, reject) {
        var t = db.transaction(STORE, mode), s = t.objectStore(STORE), out;
        fn(s, function (v) { out = v; });
        t.oncomplete = function () { db.close(); resolve(out); };
        t.onerror = t.onabort = function () { db.close(); reject(t.error); };
      });
    });
  }
  /** Keep only CATIA files and zips; returns the accepted File list. */
  function accept(list) {
    return Array.prototype.filter.call(list || [], function (f) { return OK.test(f.name); });
  }
  /** Store the files for the viewer. Resolves when they are saved. */
  function put(files) {
    var entry = { at: Date.now(), files: files.map(function (f) { return { name: f.name, type: f.type, data: f }; }) };
    return tx("readwrite", function (s) { s.put(entry, KEY); });
  }
  /** Take the pending files once (they are deleted as they are read).
      Resolves to { status: "ok" | "empty" | "expired" | "blocked", files: File[] }. */
  function take() {
    return tx("readwrite", function (s, done) {
      var req = s.get(KEY);
      req.onsuccess = function () {
        var e = req.result;
        s.delete(KEY);
        if (!e) { done({ status: "empty", files: [] }); return; }
        if (typeof e.at !== "number" || Date.now() - e.at > MAX_AGE_MS) {
          done({ status: "expired", files: [] });
          return;
        }
        var files = (e.files || []).map(function (f) {
          return new File([f.data], f.name, { type: f.type || "application/octet-stream" });
        });
        if (!files.length) { done({ status: "empty", files: [] }); return; }
        done({ status: "ok", files: files });
      };
    }).catch(function () { return { status: "blocked", files: [] }; });
  }
  root.CardisHandoff = { accept: accept, put: put, take: take };
})(typeof window !== "undefined" ? window : globalThis);
