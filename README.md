## ClipCloud

**Author:** alexmrgit (ClipLabs)
**Version:** 0.1.0
**Type:** tool
**Source:** https://github.com/alexmrgit/dify-plugin-clipcloud

### Description

Make images from text prompts in 35 ready-made styles: photos, portraits, anime, watercolor, pixel art, pop art, Full HD and 4K. You write the prompt and pick a style. There are no models, samplers or sizes to tune.

The images come back as files (WebP), so you can show them in chat, pass them to the next node or save them.

ClipCloud is ClipLabs' own text-to-image service and runs on its own servers. Every API key gets 25 free images a day.

![Examples of 12 styles with prices](_assets/styles-showcase.jpg)

### Quick start

1. Get a free ClipCloud API key (starts with `clip-`) in the web panel https://clipcloud.cliplabs.top/panel/ or in the Telegram bot @clipcloudbot.
2. In Dify open **Integrations > Tools**, find **ClipCloud** and click **Authorize**. Keep "ClipCloud API key (direct)" and paste the key.
3. Add **Generate Image** to an agent or a workflow and ask for a picture, for example "a cozy cabin in a snowy forest at dusk".

Saving the key runs one free request to check it. Nothing is generated.

### Tools

| Tool | What it does | Cost |
|---|---|---|
| Generate Image | Starts a generation and waits for the images | price of the style per image |
| Get Image | Waits for a generation started earlier, by its `creation_id` | free |
| List Styles | All 35 styles with size and price per image | free |
| Check Balance | Paid balance and free images left today | free |

Generate Image parameters:

| Parameter | Default | Notes |
|---|---|---|
| `prompt` | | What should be in the picture. English works best. |
| `style` | `HD-HQ` (1024x1024) | The list shows size and price of each style. |
| `count` | 1 | 1 to 10 images. Each image is billed. |
| `negative_prompt` | | What to avoid, for example "text, watermark, blurry". |
| `wait_seconds` | 240 | How long the call may run, at most 240 seconds. See "Slow styles". |

### Usage

**Agent or chatflow.** Add the ClipCloud tools to the agent. The model picks the style and calls Generate Image. If the images are not ready in time, it gets a `creation_id` and calls Get Image.

**Workflow.** Add Generate Image and use its `files` output.

![Workflow: Start, Generate Image, End, with the finished image](_assets/screenshot-workflow.jpg)

Outputs of Generate Image and Get Image:

| Output | Meaning |
|---|---|
| `files` | the images (WebP) |
| `status` | `succeeded`; `in_progress` (still running); `failed` (no image, nothing billed); `error` (could not finish waiting, the generation may still finish) |
| `creation_id` | the id for Get Image |
| `message` | cost, content filter notes, or why it failed |
| `text`, `json` | the same, for a model or a Code node |

### Slow styles

Small styles take about 1 to 5 minutes. Full HD, 4K and upscaled styles can take 15 minutes or more at busy times. Free images wait in a slower queue than paid ones.

A self-hosted Dify stops a plugin tool call after 600 seconds (`PLUGIN_MAX_EXECUTION_TIMEOUT` of the plugin daemon). On Dify Cloud plugins run in serverless mode, which closes a call after 300 seconds without output. So one call runs at most 240 seconds and then returns `status: in_progress` with the `creation_id`. The generation keeps running.

To wait longer in a workflow, add **Get Image** after Generate Image and give it the `creation_id`. It waits up to 240 seconds more and returns at once when the images are already done. Add more Get Image nodes for 4K, and use the `files` of the last one. If the images were already done, Get Image just downloads them again right away. Checking is free.

`status: error` means the plugin could not finish, and `message` says why. After network errors the generation may still finish: run Get Image with the same `creation_id`. With a wrong id or key, fix that first.

Do not run Generate Image again because it was slow, and do not turn on **Retry on failure** for the Generate Image node. Each new run starts and bills a new generation. Use Get Image.

### Ways to pay

The default is a ClipCloud API key. You can also use an account you already have elsewhere. Pick the route in the **How you pay** field when you add the key.

| Route | Key | Address the plugin calls |
|---|---|---|
| ClipCloud API key (default) | `clip-...` | `https://clipcloud.clipai.pro`, or the mirror `https://clipcloud-rumirror.clipai.pro` (field **ClipCloud address**) |
| api.market | your api.market key, with a ClipCloud subscription | `https://prod.api.market/api/v1/cliplabs/clipcloud` |
| Apify | your Apify API token (Console > Settings > API & Integrations) | `https://api.apify.com/v2`, actor `cliplabs/clipcloud-image-generator` |

You can add several keys and choose one per node.

### Prices

Each style has its own price per image. With a ClipCloud key, prices are in credits: 1 credit = $0.0025. For example `lowquality` $0.0005, `HD-HQ` $0.0048, `HQ-4K-h` $0.0145. The full list is on https://clipcloud.cliplabs.top/pricing/ and in the List Styles tool.

- The Style list in Generate Image shows prices for a ClipCloud key.
- api.market and Apify have their own prices: see the api.market listing or the actor page. List Styles shows the api.market prices when you use that route.
- Images removed by the content filter cost nothing.

### Errors

| Message | What to do |
|---|---|
| The key was not accepted | Check the key and the route in the settings. |
| Not enough balance | Top up in the web panel or in @clipcloudbot, or wait for tomorrow's free images. |
| The content filter blocked all images | Rephrase the prompt. |
| ClipCloud did not find generation ... in 3 checks | The result has `status: error`. If the id is right, run Get Image with it later. If not, use the `creation_id` exactly as returned. |
| Generation was not found | Use the `creation_id` exactly as returned. Ids are kept for a limited time. |
| The request to start the generation broke off | It may have started anyway. Check the balance or the history in the web panel before you try again. |

Image links from ClipCloud are temporary, so the plugin downloads the images right away and hands them to Dify as files.

### Privacy

The plugin sends your prompt and settings only to the service you chose. See [PRIVACY.md](PRIVACY.md).

### Support

Email support@clipcloud.cliplabs.top, docs https://clipcloud.cliplabs.top/docs/, issues on GitHub: https://github.com/alexmrgit/dify-plugin-clipcloud/issues
