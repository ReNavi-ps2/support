function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json; charset=utf-8' },
  });
}

async function parseKofiPayload(request) {
  const ct = (request.headers.get('content-type') || '').toLowerCase();
  if (ct.includes('application/json')) {
    return await request.json();
  }
  const raw = await request.text();
  const params = new URLSearchParams(raw);
  const data = params.get('data');
  if (!data) {
    throw new Error('missing data field');
  }
  return JSON.parse(data);
}

export default {
  async fetch(request, env) {
    if (request.method === 'GET') {
      return new Response('ok', { status: 200 });
    }
    if (request.method !== 'POST') {
      return new Response('Method Not Allowed', { status: 405 });
    }

    const expectedToken = String(env.KOFI_VERIFICATION_TOKEN || '').trim();
    const ghToken = String(env.GITHUB_TOKEN || '').trim();
    if (!expectedToken || !ghToken) {
      console.error('kofi: missing worker secrets');
      return jsonResponse({ error: 'missing worker secrets' }, 500);
    }

    let payload;
    try {
      payload = await parseKofiPayload(request);
    } catch (err) {
      console.error('kofi: invalid payload', err.message);
      return jsonResponse({ error: 'invalid payload' }, 400);
    }

    const gotToken = String(payload?.verification_token || '').trim();
    if (!payload || gotToken !== expectedToken) {
      console.error('kofi: token mismatch', {
        gotLen: gotToken.length,
        expectedLen: expectedToken.length,
      });
      return jsonResponse({ error: 'invalid verification token' }, 401);
    }

    if (payload.is_public !== true) {
      console.log('kofi: ignored not_public', {
        from_name: payload.from_name,
        type: payload.type,
      });
      return jsonResponse({ status: 'ignored', reason: 'not_public' }, 200);
    }

    const fromName = String(payload.from_name || '').trim();
    if (!fromName) {
      console.log('kofi: ignored empty_name');
      return jsonResponse({ status: 'ignored', reason: 'empty_name' }, 200);
    }

    const repo = env.GITHUB_REPO || 'ReNavi-ps2/support';
    const ghRes = await fetch(`https://api.github.com/repos/${repo}/dispatches`, {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${ghToken}`,
        Accept: 'application/vnd.github+json',
        'Content-Type': 'application/json',
        'User-Agent': 'renavi-kofi-worker',
        'X-GitHub-Api-Version': '2022-11-28',
      },
      body: JSON.stringify({
        event_type: 'kofi_donation',
        client_payload: {
          from_name: fromName,
          message: String(payload.message || '').trim(),
          amount: String(payload.amount ?? ''),
          timestamp: String(payload.timestamp ?? ''),
          is_public: true,
          type: String(payload.type ?? ''),
          tx_id: String(payload.kofi_transaction_id || payload.message_id || ''),
        },
      }),
    });

    if (!ghRes.ok) {
      const errText = await ghRes.text();
      console.error('kofi: github dispatch failed', { status: ghRes.status, detail: errText });
      return jsonResponse({ error: 'github dispatch failed', status: ghRes.status, detail: errText }, 502);
    }

    console.log('kofi: dispatched', { from_name: fromName, type: payload.type });
    return jsonResponse({ status: 'dispatched', nick: fromName }, 200);
  },
};
