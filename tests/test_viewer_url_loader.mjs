import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_REMOTE_FETCH_CONCURRENCY,
  REMOTE_FETCH_LIMITS,
  RemoteFetchError,
  buildDirectLink,
  buildEmbedSnippet,
  buildEmbedUrl,
  buildViewerHash,
  escapeHtmlAttr,
  fetchRemoteModels,
  filenameFromResponse,
  formatDisplayParams,
  formatSectionCut,
  formatViewPose,
  parseContentDispositionFilename,
  parseDisplayParams,
  parseUrlList,
  parseViewerHash,
  sanitizeFilename,
  validateRemoteModelUrl,
} from "../site/viewer/url_loader.js";
import { DEFAULT_DISPLAY_SETTINGS } from "../site/viewer/display_snapshot.js";

test("validateRemoteModelUrl allows https and localhost/127.0.0.1 http, rejects unsafe schemes", () => {
  assert.equal(validateRemoteModelUrl("https://example.com/a.CATPart").href, "https://example.com/a.CATPart");
  assert.equal(validateRemoteModelUrl("  https://cdn.example.org/models/sub.zip  ").href, "https://cdn.example.org/models/sub.zip");
  assert.equal(validateRemoteModelUrl("http://localhost:8080/a.CATPart").href, "http://localhost:8080/a.CATPart");
  assert.equal(validateRemoteModelUrl("http://127.0.0.1:9000/a.CATPart").href, "http://127.0.0.1:9000/a.CATPart");

  for (const bad of [
    "",
    "   ",
    "http://example.com/a.CATPart",
    "file:///etc/passwd",
    "javascript:alert(1)",
    "data:application/octet-stream;base64,AAAA",
    "ftp://example.com/a.CATPart",
    "not-a-url",
  ]) {
    assert.throws(
      () => validateRemoteModelUrl(bad),
      (err) => err instanceof RemoteFetchError && err.error_class === "invalid-url-scheme",
      `expected invalid-url-scheme for ${bad}`,
    );
  }
});

test("parseUrlList parses multi-line URLs and ignores blank lines", () => {
  const urls = parseUrlList(`
    https://example.com/asm.CATProduct

    https://example.com/part1.CATPart
    https://example.com/part2.CATPart
  `);
  assert.deepEqual(urls, [
    "https://example.com/asm.CATProduct",
    "https://example.com/part1.CATPart",
    "https://example.com/part2.CATPart",
  ]);
  assert.throws(
    () => parseUrlList("   \n\n  "),
    (err) => err instanceof RemoteFetchError && err.error_class === "invalid-url-scheme",
  );
});

test("filename derivation and sanitization handles Content-Disposition and path traversal", () => {
  assert.equal(
    parseContentDispositionFilename('attachment; filename="bracket.CATPart"'),
    "bracket.CATPart",
  );
  assert.equal(
    parseContentDispositionFilename("attachment; filename*=UTF-8''my%20part.CATPart"),
    "my part.CATPart",
  );
  assert.equal(sanitizeFilename("../../secret/evil.CATPart"), "evil.CATPart");
  assert.equal(sanitizeFilename("C:\\temp\\..\\part<1>.CATPart"), "part_1_.CATPart");
  assert.equal(sanitizeFilename("...", "fallback.CATPart"), "fallback.CATPart");

  const resWithCd = { headers: new Headers({ "content-disposition": 'attachment; filename="shaft.CATPart"' }) };
  assert.equal(filenameFromResponse("https://example.com/download?id=9", resWithCd, 0), "shaft.CATPart");

  const resWithoutCd = { headers: new Headers() };
  assert.equal(filenameFromResponse("https://example.com/files/housing%20v2.CATPart?token=abc", resWithoutCd, 0), "housing v2.CATPart");
});

test("fetchRemoteModels downloads single and multi-file models into File objects", async () => {
  const calls = [];
  const mockFetch = async (url, init) => {
    calls.push({ url, init });
    const payload = new Uint8Array([0x50, 0x4b, 0x03, 0x04]);
    return new Response(payload, {
      status: 200,
      headers: {
        "content-type": "application/octet-stream",
        "content-length": String(payload.byteLength),
      },
    });
  };

  const { files, urls } = await fetchRemoteModels(
    ["https://example.com/a.CATProduct", "https://example.com/b.CATPart"],
    { fetchImpl: mockFetch },
  );
  assert.equal(calls.length, 2);
  assert.equal(calls[0].init.mode, "cors");
  assert.equal(calls[0].init.credentials, "omit");
  assert.deepEqual(urls, ["https://example.com/a.CATProduct", "https://example.com/b.CATPart"]);
  assert.equal(files.length, 2);
  assert.equal(files[0].name, "a.CATProduct");
  assert.equal(files[1].name, "b.CATPart");
  assert.equal(files[0].size, 4);
});

test("fetchRemoteModels rejects disallowed schemes before calling fetch", async () => {
  let called = false;
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/a.CATPart", "javascript:alert(1)"], {
      fetchImpl: async () => {
        called = true;
        return new Response("ok");
      },
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "invalid-url-scheme",
  );
  assert.equal(called, false);
});

test("fetchRemoteModels classifies HTTP status errors and CORS network errors", async () => {
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/missing.CATPart"], {
      fetchImpl: async () => new Response("not found", { status: 404, statusText: "Not Found" }),
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-http-error" && err.status === 404,
  );

  await assert.rejects(
    () => fetchRemoteModels(["https://blocked.example.com/part.CATPart"], {
      fetchImpl: async () => {
        throw new TypeError("Failed to fetch");
      },
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-cors-error",
  );
});

test("fetchRemoteModels enforces per-file and total size limits and aborts oversized streams", async () => {
  assert.equal(REMOTE_FETCH_LIMITS.maxFileBytes, 128 * 1024 * 1024);
  assert.equal(REMOTE_FETCH_LIMITS.maxTotalBytes, 512 * 1024 * 1024);

  // Content-Length header upfront abort
  let abortedHeader = false;
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/huge.CATPart"], {
      maxFileBytes: 1024,
      fetchImpl: async (_url, init) => {
        init.signal.addEventListener("abort", () => { abortedHeader = true; });
        return new Response(new Uint8Array(10), {
          status: 200,
          headers: { "content-length": "2048" },
        });
      },
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
  assert.equal(abortedHeader, true);

  // Streaming body without Content-Length aborts via AbortController
  let abortedStream = false;
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/stream.CATPart"], {
      maxFileBytes: 100,
      fetchImpl: async (_url, init) => {
        init.signal.addEventListener("abort", () => { abortedStream = true; });
        const stream = new ReadableStream({
          start(controller) {
            controller.enqueue(new Uint8Array(60));
            controller.enqueue(new Uint8Array(60));
            controller.close();
          },
        });
        return new Response(stream, { status: 200 });
      },
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
  assert.equal(abortedStream, true);

  // Total limit across multiple files
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/a.CATPart", "https://example.com/b.CATPart"], {
      maxFileBytes: 100,
      maxTotalBytes: 150,
      fetchImpl: async () => new Response(new Uint8Array(90), { status: 200 }),
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
});

test("fetchRemoteModels bounds in-flight concurrency, preserves file order under staggered delays, and reports monotonic progress", async () => {
  assert.equal(DEFAULT_REMOTE_FETCH_CONCURRENCY, 4);

  const inputUrls = Array.from({ length: 10 }, (_, i) => `https://example.com/part-${i}.CATPart`);
  // Earlier files take longer so responses complete out of order.
  const delaysMs = [50, 5, 40, 10, 35, 5, 30, 10, 20, 5];

  let inFlight = 0;
  let maxInFlight = 0;
  const progressEvents = [];

  const mockFetch = async (url) => {
    inFlight += 1;
    if (inFlight > maxInFlight) maxInFlight = inFlight;
    const idx = Number(/part-(\d+)\.CATPart/.exec(url)[1]);
    await new Promise((resolve) => setTimeout(resolve, delaysMs[idx]));
    inFlight -= 1;
    return new Response(new Uint8Array([idx, idx + 1, idx + 2]), {
      status: 200,
      headers: { "content-type": "application/octet-stream", "content-length": "3" },
    });
  };

  const { files, urls } = await fetchRemoteModels(inputUrls, {
    concurrency: 3,
    fetchImpl: mockFetch,
    onProgress: (info) => progressEvents.push(info),
  });

  assert.equal(maxInFlight, 3);
  assert.deepEqual(urls, inputUrls);
  assert.equal(files.length, inputUrls.length);
  for (let i = 0; i < inputUrls.length; i++) {
    assert.equal(files[i].name, `part-${i}.CATPart`);
    const content = new Uint8Array(await files[i].arrayBuffer());
    assert.deepEqual(Array.from(content), [i, i + 1, i + 2]);
  }

  assert.equal(progressEvents.length, inputUrls.length);
  assert.deepEqual(
    progressEvents.map((e) => e.index),
    Array.from({ length: inputUrls.length }, (_, i) => i + 1),
  );
  assert.ok(progressEvents.every((e) => e.total === inputUrls.length));

  // Invalid concurrency values fall back to DEFAULT_REMOTE_FETCH_CONCURRENCY (4)
  for (const invalid of [0, -2, NaN, Infinity, "2", 0.5, null]) {
    let active = 0;
    let peak = 0;
    await fetchRemoteModels(inputUrls.slice(0, 6), {
      concurrency: invalid,
      fetchImpl: async () => {
        active += 1;
        if (active > peak) peak = active;
        await new Promise((resolve) => setTimeout(resolve, 10));
        active -= 1;
        return new Response(new Uint8Array([1]), { status: 200 });
      },
    });
    assert.equal(peak, DEFAULT_REMOTE_FETCH_CONCURRENCY, `expected default concurrency for ${String(invalid)}`);
  }
});

test("fetchRemoteModels aborts in-flight siblings on HTTP error and preserves the first RemoteFetchError", async () => {
  const inputUrls = Array.from({ length: 8 }, (_, i) => `https://example.com/item-${i}.CATPart`);
  const requested = [];
  const aborted = [];

  const mockFetch = (url, init) => new Promise((resolve, reject) => {
    const idx = Number(/item-(\d+)\.CATPart/.exec(url)[1]);
    requested.push(idx);
    if (idx === 1) {
      setTimeout(() => {
        resolve(new Response("not found", { status: 404, statusText: "Not Found" }));
      }, 10);
      return;
    }
    const timer = setTimeout(() => {
      resolve(new Response(new Uint8Array([idx]), { status: 200 }));
    }, 500);
    init.signal.addEventListener("abort", () => {
      clearTimeout(timer);
      aborted.push(idx);
      const abortErr = new Error("The operation was aborted");
      abortErr.name = "AbortError";
      reject(abortErr);
    }, { once: true });
  });

  await assert.rejects(
    () => fetchRemoteModels(inputUrls, { concurrency: 4, fetchImpl: mockFetch }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-http-error" && err.status === 404,
  );

  // Only the initial batch of 4 should have been claimed; siblings 0, 2, 3 must be aborted.
  assert.deepEqual(requested.slice().sort((a, b) => a - b), [0, 1, 2, 3]);
  assert.deepEqual(aborted.slice().sort((a, b) => a - b), [0, 2, 3]);
});

test("fetchRemoteModels enforces shared maxTotalBytes across concurrent workers and aborts siblings", async () => {
  // Streaming path
  const streamUrls = Array.from({ length: 6 }, (_, i) => `https://example.com/stream-${i}.CATPart`);
  const streamRequested = [];
  const streamAborted = [];

  const mockStreamFetch = (url, init) => new Promise((resolve, reject) => {
    const idx = Number(/stream-(\d+)\.CATPart/.exec(url)[1]);
    streamRequested.push(idx);
    if (idx === 2) {
      const timer = setTimeout(() => {
        resolve(new Response(new Uint8Array(10), { status: 200 }));
      }, 500);
      init.signal.addEventListener("abort", () => {
        clearTimeout(timer);
        streamAborted.push(idx);
        const abortErr = new Error("Aborted");
        abortErr.name = "AbortError";
        reject(abortErr);
      }, { once: true });
      return;
    }
    setTimeout(() => {
      let holdTimer = null;
      const stream = new ReadableStream({
        start(controller) {
          controller.enqueue(new Uint8Array(90));
          if (idx === 0) {
            // Keep stream 0 open so worker 0 stays in-flight while stream 1 breaches maxTotalBytes.
            holdTimer = setTimeout(() => {
              try { controller.close(); } catch { /* ignore */ }
            }, 500);
            init.signal.addEventListener("abort", () => {
              clearTimeout(holdTimer);
              streamAborted.push(idx);
              try { controller.error(new Error("Aborted")); } catch { /* ignore */ }
            }, { once: true });
          } else {
            controller.close();
          }
        },
        cancel() {
          clearTimeout(holdTimer);
        },
      });
      resolve(new Response(stream, { status: 200 }));
    }, idx === 0 ? 5 : 20);
  });

  await assert.rejects(
    () => fetchRemoteModels(streamUrls, {
      concurrency: 3,
      maxFileBytes: 100,
      maxTotalBytes: 150,
      fetchImpl: mockStreamFetch,
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
  assert.deepEqual(streamRequested.slice().sort((a, b) => a - b), [0, 1, 2]);
  assert.deepEqual(streamAborted.slice().sort((a, b) => a - b), [0, 2]);

  // Fallback arrayBuffer() path (responses without response.body.getReader)
  const fallbackUrls = Array.from({ length: 4 }, (_, i) => `https://example.com/buf-${i}.CATPart`);
  const fallbackAborted = [];

  const mockFallbackFetch = (url, init) => new Promise((resolve, reject) => {
    const idx = Number(/buf-(\d+)\.CATPart/.exec(url)[1]);
    if (idx === 2) {
      const timer = setTimeout(() => {
        resolve({
          ok: true,
          status: 200,
          headers: new Headers(),
          arrayBuffer: async () => new Uint8Array(10).buffer,
        });
      }, 500);
      init.signal.addEventListener("abort", () => {
        clearTimeout(timer);
        fallbackAborted.push(idx);
        const abortErr = new Error("Aborted");
        abortErr.name = "AbortError";
        reject(abortErr);
      }, { once: true });
      return;
    }
    setTimeout(() => {
      resolve({
        ok: true,
        status: 200,
        headers: new Headers(),
        arrayBuffer: async () => new Uint8Array(90).buffer,
      });
    }, idx === 0 ? 5 : 15);
  });

  await assert.rejects(
    () => fetchRemoteModels(fallbackUrls, {
      concurrency: 3,
      maxFileBytes: 100,
      maxTotalBytes: 150,
      fetchImpl: mockFallbackFetch,
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
  assert.deepEqual(fallbackAborted, [2]);
});

test("parseViewerHash and buildViewerHash round-trip multi-file models, view, and cut", () => {
  const models = [
    "https://example.com/dir/asm.CATProduct",
    "https://example.com/dir/part1.CATPart?v=2",
  ];
  const hash = buildViewerHash({
    models,
    view: "0.785,1.047,50,0,0,0,0,0,1",
    cut: "x:450",
  });
  assert.ok(hash.startsWith("#model="));
  const parsed = parseViewerHash(hash);
  assert.deepEqual(parsed.models, models);
  assert.equal(parsed.view, "0.785,1.047,50,0,0,0,0,0,1");
  assert.equal(parsed.cut, "x:450");

  // Also handles unencoded plain #model=https://...
  const plain = parseViewerHash("#model=https://example.com/a.CATPart&cut=y:250");
  assert.deepEqual(plain.models, ["https://example.com/a.CATPart"]);
  assert.equal(plain.cut, "y:250");
});

test("buildDirectLink and buildEmbedUrl handle URL-loaded models, samples, and ES/EN S42 paths", () => {
  const pose = { az: 0.5, pol: 1.1, radius: 10, target: [1, 2, 3], up: [0, 0, 1] };
  const cut = { active: true, axis: "z", slider: 600 };

  assert.equal(formatViewPose(pose), "0.5,1.1,10,1,2,3,0,0,1");
  assert.equal(formatSectionCut(cut), "z:600");
  assert.equal(formatSectionCut({ active: false, axis: "z", slider: 600 }), null);

  // URL-loaded model from English viewer
  const directRemote = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { models: ["https://cdn.example/part.CATPart"] },
    pose,
    cut,
    includeCamera: true,
    includeCut: true,
  });
  assert.ok(directRemote.startsWith("https://cardis.example/viewer/viewer.html#model="));
  const parsedRemote = parseViewerHash(new URL(directRemote).hash);
  assert.deepEqual(parsedRemote.models, ["https://cdn.example/part.CATPart"]);
  assert.equal(parsedRemote.view, "0.5,1.1,10,1,2,3,0,0,1");
  assert.equal(parsedRemote.cut, "z:600");

  // Orthographic projection round-trips in both query and hash links
  const directOrthoSample = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { sample: "samples/box.sample" },
    pose,
    projection: "orthographic",
    includeCamera: true,
    includeCut: false,
  });
  assert.equal(new URL(directOrthoSample).searchParams.get("proj"), "ortho");

  const directOrthoRemote = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { models: ["https://cdn.example/part.CATPart"] },
    pose,
    projection: "orthographic",
    includeCamera: true,
    includeCut: false,
  });
  assert.equal(parseViewerHash(new URL(directOrthoRemote).hash).proj, "ortho");

  // Embed URL from Spanish viewer resolves to /viewer/embed.html and normalizes flatAssembly path
  const embedFromEs = buildEmbedUrl({
    pageUrl: "https://cardis.example/es/viewer.html?flatAssembly=../viewer/assets/s42/assembly.json",
    shareSource: { flatAssembly: "../viewer/assets/s42/assembly.json" },
    pose,
    cut,
    includeCamera: false,
    includeCut: false,
  });
  assert.equal(
    embedFromEs,
    "https://cardis.example/viewer/embed.html?flatAssembly=assets%2Fs42%2Fassembly.json",
  );
});

test("formatSectionCut, buildDirectLink, and buildEmbedUrl carry multi-axis and flipped cuts", () => {
  const pose = { az: 0.5, pol: 1.1, radius: 10, target: [1, 2, 3], up: [0, 0, 1] };
  const multiCutState = {
    open: true,
    showPlanes: true,
    axes: {
      x: { enabled: true, flipped: true, slider: 580, offset: null },
      y: { enabled: false, flipped: false, slider: 500, offset: null },
      z: { enabled: true, flipped: false, slider: 420, offset: null },
    },
  };

  assert.equal(formatSectionCut(multiCutState), "-x:580,z:420");
  assert.equal(formatSectionCut({ ...multiCutState, open: false }), null);
  assert.equal(formatSectionCut("-x:580,z:420"), "-x:580,z:420");
  assert.equal(formatSectionCut("invalid"), null);

  // Remote hash direct link carries multi-axis cut + orthographic projection
  const directRemote = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { models: ["https://cdn.example/part.CATPart"] },
    pose,
    cut: multiCutState,
    projection: "orthographic",
    includeCamera: true,
    includeCut: true,
  });
  const parsedDirect = parseViewerHash(new URL(directRemote).hash);
  assert.equal(parsedDirect.cut, "-x:580,z:420");
  assert.equal(parsedDirect.proj, "ortho");

  // Sample query direct link carries multi-axis cut
  const directSample = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { sample: "box.sample" },
    pose,
    cut: multiCutState,
    includeCamera: true,
    includeCut: true,
  });
  assert.equal(new URL(directSample).searchParams.get("cut"), "-x:580,z:420");

  // Embed URL carries multi-axis cut for both remote hash and query sources
  const embedRemote = buildEmbedUrl({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { models: ["https://cdn.example/part.CATPart"] },
    pose,
    cut: multiCutState,
    includeCamera: true,
    includeCut: true,
  });
  const parsedEmbed = parseViewerHash(new URL(embedRemote).hash);
  assert.equal(parsedEmbed.cut, "-x:580,z:420");

  const embedSample = buildEmbedUrl({
    pageUrl: "https://cardis.example/es/viewer.html",
    shareSource: { sample: "box.sample" },
    pose,
    cut: multiCutState,
    includeCamera: false,
    includeCut: true,
  });
  const embedSampleUrl = new URL(embedSample);
  assert.equal(embedSampleUrl.pathname, "/viewer/embed.html");
  assert.equal(embedSampleUrl.searchParams.get("cut"), "-x:580,z:420");
});

test("buildEmbedSnippet sanitizes URLs and escapes HTML attribute injection attempts", () => {
  assert.equal(escapeHtmlAttr('a"b<c>&\'d'), "a&quot;b&lt;c&gt;&amp;&#39;d");

  const embedUrl =
    "https://cardis.example/viewer/embed.html#model=https%3A%2F%2Fexample.com%2Fa.CATPart";
  const snippet = buildEmbedSnippet(embedUrl);
  assert.equal(
    snippet,
    '<iframe\n  src="https://cardis.example/viewer/embed.html#model=https%3A%2F%2Fexample.com%2Fa.CATPart"\n  title="CARDIS 3D model viewer"\n  width="100%" height="480" frameborder="0"></iframe>',
  );

  // Custom title is trimmed and emitted
  const customTitle = buildEmbedSnippet(embedUrl, { title: "  Submarine S42 Hull  " });
  assert.equal(
    customTitle,
    '<iframe\n  src="https://cardis.example/viewer/embed.html#model=https%3A%2F%2Fexample.com%2Fa.CATPart"\n  title="Submarine S42 Hull"\n  width="100%" height="480" frameborder="0"></iframe>',
  );

  // Blank or whitespace-only titles fall back to the default accessible name
  for (const blank of ["", "   ", "\t\n", null, undefined]) {
    const fallback = buildEmbedSnippet(embedUrl, { title: blank });
    assert.equal(fallback.includes('title="CARDIS 3D model viewer"'), true);
  }

  // Title attribute escapes HTML special characters and prevents attribute injection
  const escapedTitle = buildEmbedSnippet(embedUrl, {
    title: 'Bracket "A" <1> & \'2\' onload="alert(1)"',
  });
  assert.equal(
    escapedTitle.includes(
      'title="Bracket &quot;A&quot; &lt;1&gt; &amp; &#39;2&#39; onload=&quot;alert(1)&quot;"',
    ),
    true,
  );
  assert.equal(escapedTitle.includes('onload="alert(1)"'), false);

  // Injection attempt in hash gets percent-encoded by URL and attribute-escaped
  const crafted = buildEmbedSnippet(
    'https://cardis.example/viewer/embed.html#model=https://example.com/" onload="alert(1)',
  );
  assert.equal(crafted.includes('onload="alert(1)"'), false);
  assert.equal(crafted.match(/<iframe/g).length, 1);

  assert.throws(
    () => buildEmbedSnippet("javascript:alert(1)"),
    (err) => err instanceof RemoteFetchError && err.error_class === "invalid-url-scheme",
  );
});

test("fetchRemoteModels caps concurrency, preserves input order, and reports monotonic progress", async () => {
  assert.equal(DEFAULT_REMOTE_FETCH_CONCURRENCY, 4);

  const urls = Array.from({ length: 6 }, (_, i) => `https://example.com/?id=${i}`);
  let inFlight = 0;
  let maxInFlight = 0;
  const progressEvents = [];

  // Later URLs resolve faster than earlier URLs to test out-of-order completion.
  const delaysMs = [60, 45, 30, 15, 10, 5];

  const { files, urls: returnedUrls } = await fetchRemoteModels(urls, {
    concurrency: 3,
    onProgress: (ev) => progressEvents.push(ev),
    fetchImpl: async (url) => {
      const idx = Number(new URL(url).searchParams.get("id"));
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      try {
        await new Promise((r) => setTimeout(r, delaysMs[idx]));
        return new Response(new Uint8Array([idx + 1, idx + 2]), {
          status: 200,
          headers: { "content-type": "application/octet-stream" },
        });
      } finally {
        inFlight -= 1;
      }
    },
  });

  assert.equal(maxInFlight, 3);
  assert.deepEqual(returnedUrls, urls);
  assert.equal(files.length, 6);
  for (let i = 0; i < 6; i += 1) {
    // Fallback filenames use the original 0-based input index (model-1..model-6).
    assert.equal(files[i].name, `model-${i + 1}.CATPart`);
    const bytes = new Uint8Array(await files[i].arrayBuffer());
    assert.deepEqual(bytes, new Uint8Array([i + 1, i + 2]));
  }

  // Progress indices must be strictly monotonic 1..6.
  assert.deepEqual(
    progressEvents.map((e) => e.index),
    [1, 2, 3, 4, 5, 6],
  );
  assert.ok(progressEvents.every((e) => e.total === 6 && typeof e.url === "string"));
});

test("fetchRemoteModels aborts sibling in-flight fetches on HTTP error, oversized concurrent batch, and external signal", async () => {
  // 1. HTTP error aborts sibling in-flight request
  let siblingAbortedOnHttp = false;
  await assert.rejects(
    () => fetchRemoteModels(
      ["https://example.com/slow.CATPart", "https://example.com/missing.CATPart"],
      {
        concurrency: 2,
        fetchImpl: async (url, init) => {
          if (url.endsWith("missing.CATPart")) {
            await new Promise((r) => setTimeout(r, 10));
            return new Response("not found", { status: 404, statusText: "Not Found" });
          }
          return new Promise((_resolve, reject) => {
            init.signal.addEventListener("abort", () => {
              siblingAbortedOnHttp = true;
              reject(new DOMException("Aborted", "AbortError"));
            }, { once: true });
          });
        },
      },
    ),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-http-error" && err.status === 404,
  );
  assert.equal(siblingAbortedOnHttp, true);

  // 2. Concurrent Content-Length headers exceeding maxTotalBytes abort siblings
  let siblingAbortedOnHeaderTotal = false;
  await assert.rejects(
    () => fetchRemoteModels(
      [
        "https://example.com/a.CATPart",
        "https://example.com/b.CATPart",
        "https://example.com/c.CATPart",
      ],
      {
        concurrency: 3,
        maxFileBytes: 100,
        maxTotalBytes: 150,
        fetchImpl: async (url, init) => {
          if (url.endsWith("c.CATPart")) {
            return new Promise((_resolve, reject) => {
              init.signal.addEventListener("abort", () => {
                siblingAbortedOnHeaderTotal = true;
                reject(new DOMException("Aborted", "AbortError"));
              }, { once: true });
            });
          }
          if (url.endsWith("b.CATPart")) {
            await new Promise((r) => setTimeout(r, 10));
          }
          return new Response(new Uint8Array(90), {
            status: 200,
            headers: { "content-length": "90" },
          });
        },
      },
    ),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
  assert.equal(siblingAbortedOnHeaderTotal, true);

  // 3. Concurrent streaming bodies exceeding maxTotalBytes abort siblings
  let siblingAbortedOnStreamTotal = false;
  await assert.rejects(
    () => fetchRemoteModels(
      ["https://example.com/s1.CATPart", "https://example.com/s2.CATPart"],
      {
        concurrency: 2,
        maxFileBytes: 100,
        maxTotalBytes: 120,
        fetchImpl: async (url, init) => {
          if (url.endsWith("s1.CATPart")) {
            init.signal.addEventListener("abort", () => {
              siblingAbortedOnStreamTotal = true;
            }, { once: true });
            const stream = new ReadableStream({
              async start(controller) {
                controller.enqueue(new Uint8Array(70));
                await new Promise((r) => setTimeout(r, 60));
                if (!init.signal.aborted) {
                  controller.enqueue(new Uint8Array(10));
                  controller.close();
                }
              },
            });
            return new Response(stream, { status: 200 });
          }
          await new Promise((r) => setTimeout(r, 15));
          const stream = new ReadableStream({
            start(controller) {
              controller.enqueue(new Uint8Array(70));
              controller.close();
            },
          });
          return new Response(stream, { status: 200 });
        },
      },
    ),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-size-limit",
  );
  assert.equal(siblingAbortedOnStreamTotal, true);

  // 4. External AbortSignal pre-aborted makes zero fetches
  const preAborted = new AbortController();
  preAborted.abort(new Error("user cancelled"));
  let calledWhenPreAborted = false;
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/a.CATPart"], {
      signal: preAborted.signal,
      fetchImpl: async () => {
        calledWhenPreAborted = true;
        return new Response("ok");
      },
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-cors-error",
  );
  assert.equal(calledWhenPreAborted, false);

  // 5. External AbortSignal mid-flight aborts in-flight fetches
  const externalController = new AbortController();
  let abortedByExternal = false;
  setTimeout(() => externalController.abort(new Error("navigated away")), 15);
  await assert.rejects(
    () => fetchRemoteModels(["https://example.com/a.CATPart", "https://example.com/b.CATPart"], {
      signal: externalController.signal,
      fetchImpl: async (_url, init) => new Promise((_resolve, reject) => {
        init.signal.addEventListener("abort", () => {
          abortedByExternal = true;
          reject(new DOMException("Aborted", "AbortError"));
        }, { once: true });
      }),
    }),
    (err) => err instanceof RemoteFetchError && err.error_class === "remote-cors-error",
  );
  assert.equal(abortedByExternal, true);
});

test("fetchRemoteModels parallel pool reduces wall-clock fetch latency compared to serial execution", async () => {
  const urls = [
    "https://example.com/asm.CATProduct",
    "https://example.com/p1.CATPart",
    "https://example.com/p2.CATPart",
    "https://example.com/p3.CATPart",
  ];
  const delayMs = 40;
  const makeDelayedFetch = () => async () => {
    await new Promise((r) => setTimeout(r, delayMs));
    return new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
  };

  const tSerial0 = performance.now();
  await fetchRemoteModels(urls, { concurrency: 1, fetchImpl: makeDelayedFetch() });
  const serialMs = performance.now() - tSerial0;

  const tParallel0 = performance.now();
  await fetchRemoteModels(urls, { fetchImpl: makeDelayedFetch() });
  const parallelMs = performance.now() - tParallel0;

  assert.ok(
    parallelMs < serialMs * 0.65,
    `expected parallel fetch (${parallelMs.toFixed(1)}ms) to be significantly faster than serial (${serialMs.toFixed(1)}ms)`,
  );
});

test("parseDisplayParams and formatDisplayParams handle valid presets, custom hex, and invalid fallbacks", () => {
  // Defaults when empty
  const empty = parseDisplayParams({});
  assert.equal(empty.hasBg, false);
  assert.equal(empty.bgPreset, "dark");
  assert.equal(empty.bgColor, "#111214");
  assert.equal(empty.transparent, false);
  assert.equal(empty.hasEdges, false);
  assert.equal(empty.showEdges, true);
  assert.equal(empty.edgeColor, DEFAULT_DISPLAY_SETTINGS.edgeColor);
  assert.equal(empty.creaseAngleDeg, DEFAULT_DISPLAY_SETTINGS.creaseAngleDeg);
  assert.equal(empty.hasMat, false);
  assert.equal(empty.materialPreset, "native");
  assert.equal(empty.hasLight, false);
  assert.equal(empty.lightingPreset, "default");

  // Named bg presets + transparent + 6-digit hex (with and without #)
  assert.deepEqual(
    {
      bgPreset: parseDisplayParams({ bg: "light" }).bgPreset,
      bgColor: parseDisplayParams({ bg: "light" }).bgColor,
    },
    { bgPreset: "light", bgColor: "#f2efe8" },
  );
  assert.equal(parseDisplayParams({ bg: "white" }).bgColor, "#ffffff");
  const trans = parseDisplayParams({ bg: "transparent" });
  assert.equal(trans.hasBg, true);
  assert.equal(trans.transparent, true);
  assert.equal(trans.bgColor, null);
  assert.equal(parseDisplayParams({ bg: "2a3b4c" }).bgColor, "#2a3b4c");
  assert.equal(parseDisplayParams({ bg: "#2A3B4C" }).bgColor, "#2a3b4c");

  // Edges: off and <hex>,<angle>
  const edgesOff = parseDisplayParams({ edges: "off" });
  assert.equal(edgesOff.hasEdges, true);
  assert.equal(edgesOff.showEdges, false);

  const customEdges = parseDisplayParams({ edges: "ff5a36,45" });
  assert.equal(customEdges.hasEdges, true);
  assert.equal(customEdges.showEdges, true);
  assert.equal(customEdges.edgeColor, "#ff5a36");
  assert.equal(customEdges.creaseAngleDeg, 45);

  const hashEdges = parseDisplayParams({ edges: "#00aa11,0" });
  assert.equal(hashEdges.edgeColor, "#00aa11");
  assert.equal(hashEdges.creaseAngleDeg, 0);

  // Material and lighting presets
  assert.equal(parseDisplayParams({ mat: "cad-gray" }).materialPreset, "cad-gray");
  assert.equal(parseDisplayParams({ light: "soft" }).lightingPreset, "soft");
  assert.equal(parseDisplayParams({ light: "bright" }).lightingPreset, "bright");

  // Invalid values fall back to DEFAULT_DISPLAY_SETTINGS without throwing
  const bad = parseDisplayParams({
    bg: "not-a-color",
    edges: "zzzzzz,120",
    mat: "chrome",
    light: "neon",
  });
  assert.equal(bad.hasBg, false);
  assert.equal(bad.bgColor, "#111214");
  assert.equal(bad.hasEdges, false);
  assert.equal(bad.showEdges, true);
  assert.equal(bad.edgeColor, DEFAULT_DISPLAY_SETTINGS.edgeColor);
  assert.equal(bad.creaseAngleDeg, DEFAULT_DISPLAY_SETTINGS.creaseAngleDeg);
  assert.equal(bad.hasMat, false);
  assert.equal(bad.materialPreset, "native");
  assert.equal(bad.hasLight, false);
  assert.equal(bad.lightingPreset, "default");

  // Out-of-range angle (-5 or 95) falls back to default crease angle while keeping valid hex
  assert.equal(parseDisplayParams({ edges: "ff0000,-5" }).creaseAngleDeg, DEFAULT_DISPLAY_SETTINGS.creaseAngleDeg);
  assert.equal(parseDisplayParams({ edges: "ff0000,95" }).creaseAngleDeg, DEFAULT_DISPLAY_SETTINGS.creaseAngleDeg);
  assert.equal(parseDisplayParams({ edges: "ff0000,95" }).edgeColor, "#ff0000");

  // formatDisplayParams omits defaults and emits non-default settings
  assert.deepEqual(
    formatDisplayParams({
      backgroundPreset: "theme",
      themeName: "dark",
      lightingPreset: "default",
      showEdges: true,
      edgeColor: "#1c1d20",
      creaseAngleDeg: 28,
      materialPreset: "native",
    }),
    { bg: null, edges: null, mat: null, light: null },
  );
  assert.deepEqual(
    formatDisplayParams({
      backgroundPreset: "theme",
      themeName: "light",
      lightingPreset: "soft",
      showEdges: true,
      edgeColor: "#ff5a36",
      creaseAngleDeg: 45,
      materialPreset: "cad-gray",
    }),
    { bg: "light", edges: "ff5a36,45", mat: "cad-gray", light: "soft" },
  );
  assert.deepEqual(
    formatDisplayParams({
      backgroundPreset: "custom",
      customBackground: "#203040",
      showEdges: false,
    }),
    { bg: "203040", edges: "off", mat: null, light: null },
  );
});

test("buildEmbedUrl, buildDirectLink, and parseViewerHash round-trip proj=ortho and display params", () => {
  const pose = { az: 0.5, pol: 1.1, radius: 10, target: [1, 2, 3], up: [0, 0, 1] };
  const display = {
    backgroundPreset: "light",
    lightingPreset: "soft",
    materialPreset: "cad-gray",
    showEdges: true,
    edgeColor: "#ff5a36",
    creaseAngleDeg: 45,
  };

  // Remote hash embed URL round-trip
  const embedRemote = buildEmbedUrl({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { models: ["https://cdn.example/part.CATPart"] },
    pose,
    projection: "orthographic",
    display,
    includeCamera: true,
    includeCut: false,
    includeDisplay: true,
  });
  const parsedEmbedHash = parseViewerHash(new URL(embedRemote).hash);
  assert.deepEqual(parsedEmbedHash.models, ["https://cdn.example/part.CATPart"]);
  assert.equal(parsedEmbedHash.proj, "ortho");
  assert.equal(parsedEmbedHash.bg, "light");
  assert.equal(parsedEmbedHash.edges, "ff5a36,45");
  assert.equal(parsedEmbedHash.mat, "cad-gray");
  assert.equal(parsedEmbedHash.light, "soft");

  const resolvedRemote = parseDisplayParams(parsedEmbedHash);
  assert.equal(resolvedRemote.bgPreset, "light");
  assert.equal(resolvedRemote.bgColor, "#f2efe8");
  assert.equal(resolvedRemote.lightingPreset, "soft");
  assert.equal(resolvedRemote.materialPreset, "cad-gray");
  assert.equal(resolvedRemote.edgeColor, "#ff5a36");
  assert.equal(resolvedRemote.creaseAngleDeg, 45);

  // Query-based embed URL (sample) round-trip
  const embedQuery = buildEmbedUrl({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { sample: "box.sample" },
    pose,
    projection: "orthographic",
    display: { ...display, showEdges: false },
    includeCamera: true,
    includeCut: false,
    includeDisplay: true,
  });
  const embedQueryUrl = new URL(embedQuery);
  assert.equal(embedQueryUrl.searchParams.get("proj"), "ortho");
  assert.equal(embedQueryUrl.searchParams.get("bg"), "light");
  assert.equal(embedQueryUrl.searchParams.get("edges"), "off");
  assert.equal(embedQueryUrl.searchParams.get("mat"), "cad-gray");
  assert.equal(embedQueryUrl.searchParams.get("light"), "soft");

  // Direct link omits display params when includeDisplay is false
  const directNoDisplay = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { sample: "box.sample" },
    pose,
    projection: "orthographic",
    display,
    includeCamera: true,
    includeDisplay: false,
  });
  const directNoDisplayUrl = new URL(directNoDisplay);
  assert.equal(directNoDisplayUrl.searchParams.get("proj"), "ortho");
  assert.equal(directNoDisplayUrl.searchParams.get("bg"), null);
  assert.equal(directNoDisplayUrl.searchParams.get("edges"), null);
  assert.equal(directNoDisplayUrl.searchParams.get("mat"), null);
  assert.equal(directNoDisplayUrl.searchParams.get("light"), null);

  // Direct link includes display params when includeDisplay is true
  const directWithDisplay = buildDirectLink({
    pageUrl: "https://cardis.example/viewer/viewer.html",
    shareSource: { models: ["https://cdn.example/part.CATPart"] },
    pose,
    projection: "orthographic",
    display,
    includeCamera: true,
    includeDisplay: true,
  });
  const parsedDirect = parseViewerHash(new URL(directWithDisplay).hash);
  assert.equal(parsedDirect.proj, "ortho");
  assert.equal(parsedDirect.bg, "light");
  assert.equal(parsedDirect.light, "soft");
  assert.equal(parsedDirect.mat, "cad-gray");
  assert.equal(parsedDirect.edges, "ff5a36,45");
});
