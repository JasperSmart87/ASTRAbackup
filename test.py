"""
Manual local-vision smoke test.

This file is intentionally guarded so test discovery can import it without trying to
open an image file or call a local LM Studio server.
"""

from __future__ import annotations

import argparse
import base64
from pathlib import Path

from openai import OpenAI


DEFAULT_IMAGE = "combined_emotion_palette_visualization.png"
DEFAULT_BASE_URL = "http://localhost:1234/v1"
DEFAULT_MODEL = "qwen3-vl-8b-nsfw-caption-v4"


def describe_image(
    image_path: Path,
    *,
    base_url: str = DEFAULT_BASE_URL,
    model: str = DEFAULT_MODEL,
) -> str:
    if not image_path.exists():
        raise FileNotFoundError(f"Image file not found: {image_path}")

    client = OpenAI(base_url=base_url, api_key="test")
    base64_image = base64.b64encode(image_path.read_bytes()).decode("utf-8")

    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Describe this image."},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/png;base64,{base64_image}"},
                    },
                ],
            }
        ],
    )
    return response.choices[0].message.content or ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Send an image to a local vision model.")
    parser.add_argument("image", nargs="?", default=DEFAULT_IMAGE)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    try:
        print("Sending to local vision model...")
        print("\n--- RAW RESPONSE ---")
        print(describe_image(Path(args.image), base_url=args.base_url, model=args.model))
        return 0
    except Exception as e:
        print("\n--- ERROR ---")
        print(str(e))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
