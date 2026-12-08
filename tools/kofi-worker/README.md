# Ko-fi Webhook -> GitHub Actions (Cloudflare Worker)

Receives Ko-fi webhooks, checks `verification_token` and `is_public === true`, and triggers `repository_dispatch` (`kofi_donation`) on `ReNavi-ps2/support` to add the donor and rebuild Hall of Fame.

## Setup

1. Create a GitHub Fine-grained Personal Access Token scoped to `ReNavi-ps2/support` with permission **Contents: Read and write**.
2. Deploy from `tools/kofi-worker/`:
   ```sh
   npx wrangler login
   npx wrangler secret put KOFI_VERIFICATION_TOKEN   # from ko-fi.com/manage/webhooks -> Advanced
   npx wrangler secret put GITHUB_TOKEN              # fine-grained PAT from step 1
   npx wrangler deploy
   ```
3. Paste the deployed `https://renavi-kofi-webhook.<subdomain>.workers.dev` URL into `https://ko-fi.com/manage/webhooks` and click **Send Test**.

## Manual curl check

```sh
curl -i -X POST https://renavi-kofi-webhook.<subdomain>.workers.dev \
  --data-urlencode 'data={"verification_token":"<TOKEN>","from_name":"TestUser","message":"Hello!","amount":"5.00","timestamp":"2026-12-08T12:00:00Z","is_public":true,"type":"Donation"}'
```
