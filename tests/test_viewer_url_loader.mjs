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
  formatSectionCut,
  formatViewPose,
  parseContentDispositionFilename,
  parseUrlList,
  parseViewerHash,
  sanitizeFilename,
  validateRemoteModelUrl,
} from "../site/viewer/url_loader.js";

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
