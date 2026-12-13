"""Read only the MJ Description from the source PNG. Do not expose creator metadata."""

import argparse
import json
from pathlib import Path
import re
import struct
import zlib


def description(path):
    found = []
    with path.open("rb") as stream:
        if stream.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Expected a PNG source")
        while True:
            head = stream.read(8)
            if len(head) != 8:
                raise ValueError("Truncated PNG")
            size, kind = struct.unpack(">I4s", head)
            if kind not in (b"tEXt", b"iTXt", b"zTXt"):
                stream.seek(size + 4, 1)
                if kind == b"IEND":
                    break
                continue
            if size > 2**20:
                raise ValueError("PNG text chunk exceeds limit")
            data = stream.read(size)
            if stream.read(4) != struct.pack(">I", zlib.crc32(kind + data)):
                raise ValueError("Invalid metadata CRC")
            name, _, body = data.partition(b"\0")
            if name != b"Description":
                continue
            if kind == b"iTXt":
                if body[:2] not in (b"\0\0", b"\1\0"):
                    raise ValueError("Invalid international text")
                compressed = body[0]
                _, _, body = body[2:].split(b"\0", 2)
            elif kind == b"zTXt":
                if not body.startswith(b"\0"):
                    raise ValueError("Invalid compressed text")
                compressed, body = True, body[1:]
            else:
                compressed = False
            if compressed:
                decoder = zlib.decompressobj()
                body = decoder.decompress(body, 2**20)
                if not decoder.eof:
                    raise ValueError("Truncated or oversized metadata")
            found.append(body.decode("utf-8").strip())
    if len(set(found)) != 1:
        raise ValueError("Missing or ambiguous PNG Description")
    return found[0]


def extract(path):
    text = description(path)
    match = re.fullmatch(
        r"(.+?)\s+(--.+?)\s+Job ID:\s*([a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12})",
        text, re.DOTALL,
    )
    if not match:
        raise ValueError("Incomplete MJ Description: require prompt, parameters and Job ID")
    prompt, parameters, job_id = match.groups()
    return {
        "job_url": "https://www.midjourney.com/jobs/" + job_id.lower(),
        "index": None,
        "prompt": prompt,
        "parameters": parameters,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("png", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(extract(args.png), ensure_ascii=False, indent=2))
    except (ValueError, OSError, zlib.error) as error:
        parser.exit(1, f"Source check failed: {error}\n")
