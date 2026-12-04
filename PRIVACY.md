## Privacy Policy

This plugin does not collect, store or log any user data itself. It has no server of its own and no analytics.

### What is sent

- **Generate Image** sends your prompt, negative prompt, style and number of images, with your API key or token, to the service you chose in the plugin settings.
- **Get Image** sends the creation_id and your key.
- **List Styles** sends your key to ClipCloud or api.market. On the Apify route it sends nothing.
- **Check Balance** sends your key to ClipCloud (direct route) or your token to Apify. On the api.market route it sends nothing.

Each service sees the IP address of your Dify server. The plugin adds a `User-Agent` header `clipcloud-dify/<version>` so ClipLabs can see that a request came from this plugin.

### Where it goes and what is kept

- **ClipCloud** (default route): `clipcloud.clipai.pro`, or the mirror `clipcloud-rumirror.clipai.pro` if you pick it. Run by ClipLabs. ClipCloud keeps your prompts and images as its privacy policy describes; image links expire. Privacy policy: https://clipai.pro/en/privacy/
- **api.market** route: the request goes to api.market, then to a ClipLabs server, then to ClipCloud. To bill the request, ClipLabs also keeps the generation id, style, number of images, the api.market request id and the buyer id that api.market sends. api.market privacy policy: https://api.market/privacy
- **Apify** route: the request runs the actor `cliplabs/clipcloud-image-generator` in your Apify account. The prompt and the images are saved in that run's dataset and key-value store in your account, under your Apify retention settings. The actor calls ClipCloud. Apify privacy policy: https://apify.com/privacy-policy

### How it is used

Only to make the images and to show your balance. The plugin downloads the images right away and hands them to Dify as files. Dify stores them like other tool files.

### Keys

Dify stores your key encrypted in its credential store. The plugin sends it only to the service you chose, in the request header, and never writes it to logs or tool output.
