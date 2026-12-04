"""Writes tools/*.yaml from the style table in clipcloud_client.py. Run: python3 scripts/gen_yaml.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from clipcloud_client import STYLES, usd  # noqa: E402
from common import DEFAULT_WAIT, MAX_WAIT  # noqa: E402

AUTHOR = "alexmrgit"


def q(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def i18n(en, zh, indent):
    pad = " " * indent
    return "\n%sen_US: %s\n%szh_Hans: %s" % (pad, q(en), pad, q(zh))


style_options = "\n".join(
    "      - value: %s\n        label:\n          en_US: %s" % (name, q("%s, %dx%d, %s, %s" % (name, w, h, usd(c), note)))
    for name, (c, w, h, note) in STYLES.items()
)

WAIT = """  - name: wait_seconds
    type: number
    required: false
    default: %d
    min: 0
    max: %d
    label:%s
    human_description:%s
    llm_description: Leave empty to use the default.
    form: llm
""" % (
    DEFAULT_WAIT, MAX_WAIT,
    i18n("Wait (seconds)", "等待时间（秒）", 6),
    i18n("How long this call waits for the images (default %d, at most %d). If they are not ready by then, "
         "it returns the creation_id and status in_progress; then use Get Image." % (DEFAULT_WAIT, MAX_WAIT),
         "本次调用等待图片的时间（默认 %d 秒，最多 %d 秒）。超时未完成时返回 creation_id 和状态 in_progress，"
         "之后请使用 Get Image。" % (DEFAULT_WAIT, MAX_WAIT), 6),
)

OUTPUT = """output_schema:
  type: object
  properties:
    status:
      type: string
      description: succeeded, in_progress (still running, use Get Image), failed (no image, nothing billed) or error (could not finish waiting; the generation may still finish, use Get Image)
    creation_id:
      type: string
      description: id of the generation, for Get Image
    message:
      type: string
      description: cost, filter notes, or the reason of a failure
"""

generate = """identity:
  name: generate_image
  author: %(author)s
  label:%(label)s
description:
  human:%(human)s
  llm: >-
    Generates images from an English text prompt with ClipCloud and returns them as files.
    Small styles take about 1 to 5 minutes, Full HD, 4K and upscaled styles can take 15 minutes or more.
    If the result says status in_progress or error, call get_image with the creation_id. Never call generate_image
    again because it was slow or did not finish: that starts and bills a new generation.
parameters:
  - name: prompt
    type: string
    required: true
    label:%(prompt_label)s
    human_description:%(prompt_help)s
    llm_description: >-
      English description of the image: subject, setting, light, composition. Avoid asking for text in the image.
    form: llm
  - name: style
    type: select
    required: true
    default: HD-HQ
    label:%(style_label)s
    human_description:%(style_help)s
    llm_description: >-
      Style name. HD-HQ (1024x1024) is a good default. photorealistic-1 for photos, anime, aquarelle (watercolor),
      pixel-art, pop-art, FullHD-HQ-h or FullHD-HQ-v for wide or tall high quality images. lowquality is a cheap draft.
    form: llm
    options:
%(options)s
  - name: count
    type: number
    required: false
    default: 1
    min: 1
    max: 10
    label:%(count_label)s
    human_description:%(count_help)s
    llm_description: Number of images, 1 unless the user asks for more (at most 10).
    form: llm
  - name: negative_prompt
    type: string
    required: false
    label:%(neg_label)s
    human_description:%(neg_help)s
    llm_description: Things to keep out of the image, for example "text, watermark, blurry". Optional.
    form: llm
%(wait)s%(output)sextra:
  python:
    source: tools/generate_image.py
""" % dict(
    author=AUTHOR,
    label=i18n("Generate Image", "生成图片", 4),
    human=i18n("Makes images from a text prompt in one of 35 styles and returns them as files. Slow styles may return "
               "a creation_id for Get Image.",
               "根据文字描述，用 35 种风格之一生成图片，并以文件形式返回。较慢的风格可能先返回 creation_id，之后用 Get Image 获取。", 4),
    prompt_label=i18n("Prompt", "提示词", 6),
    prompt_help=i18n("What should be in the picture. English works best.", "图片中应包含的内容。使用英文效果最好。", 6),
    style_label=i18n("Style", "风格", 6),
    style_help=i18n("Look, size and list price per image with a ClipCloud key. The exact cost is shown in the result.",
                    "画面风格、尺寸和使用 ClipCloud 密钥时的每张标价。实际费用显示在结果中。", 6),
    options=style_options,
    count_label=i18n("Number of images", "图片数量", 6),
    count_help=i18n("From 1 to 10. Each image is billed.", "1 到 10 张，每张单独计费。", 6),
    neg_label=i18n("Negative prompt", "反向提示词", 6),
    neg_help=i18n('What to avoid, for example "text, watermark, blurry".', '需要避免的内容，例如 "text, watermark, blurry"。', 6),
    wait=WAIT,
    output=OUTPUT,
)

get = """identity:
  name: get_image
  author: %(author)s
  label:%(label)s
description:
  human:%(human)s
  llm: >-
    Waits for a ClipCloud generation by its creation_id and returns the images as files. Checking is free and
    starts nothing new. Call it again while the status is in_progress or error (give up after about 30 minutes).
parameters:
  - name: creation_id
    type: string
    required: true
    label:%(id_label)s
    human_description:%(id_help)s
    llm_description: The creation_id returned by generate_image, exactly as given.
    form: llm
%(wait)s%(output)sextra:
  python:
    source: tools/get_image.py
""" % dict(
    author=AUTHOR,
    label=i18n("Get Image", "获取图片", 4),
    human=i18n("Waits for a generation started by Generate Image and returns the images. Free, starts nothing new.",
               "等待由 Generate Image 发起的生成任务并返回图片。免费，不会发起新的生成。", 4),
    id_label=i18n("Creation ID", "Creation ID", 6),
    id_help=i18n("The creation_id returned by Generate Image.", "Generate Image 返回的 creation_id。", 6),
    wait=WAIT,
    output=OUTPUT,
)

styles = """identity:
  name: list_styles
  author: %s
  label:%s
description:
  human:%s
  llm: Lists the ClipCloud image styles with size and price per image. Free.
parameters: []
extra:
  python:
    source: tools/list_styles.py
""" % (AUTHOR, i18n("List Styles", "风格列表", 4),
       i18n("All 35 styles with size and price per image.", "全部 35 种风格及其尺寸和每张价格。", 4))

balance = """identity:
  name: check_balance
  author: %s
  label:%s
description:
  human:%s
  llm: >-
    Shows the balance. With a ClipCloud key: credits, dollars and free images left today. With an Apify token:
    usage this month. On api.market it points to the api.market dashboard. Free.
parameters: []
extra:
  python:
    source: tools/check_balance.py
""" % (AUTHOR, i18n("Check Balance", "查询余额", 4),
       i18n("ClipCloud key: paid balance and free images left today. Apify: usage this month. api.market: see its dashboard.",
            "ClipCloud 密钥：付费余额和今日剩余免费图片。Apify：本月用量。api.market：请查看其控制台。", 4))

for name, text in (("generate_image", generate), ("get_image", get), ("list_styles", styles), ("check_balance", balance)):
    with open(os.path.join(ROOT, "tools", name + ".yaml"), "w") as f:
        f.write(text)
print("ok")
