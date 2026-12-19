"""Unit tests for Xinpianchang Shotlab AI Canvas dissection in verdantflare-internal-download."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "skills" / "verdantflare-internal-download" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import xpc_canvas  # noqa: E402


class XpcCanvasDownloadTests(unittest.TestCase):
    def test_match_xpc_canvas_project_id(self):
        self.assertEqual(
            xpc_canvas.match_xpc_canvas_project_id(
                "https://aigc.xinpianchang.com/canvas/view/public-6b12d0219d0656aabf360e033ffb48d2"
            ),
            "6b12d0219d0656aabf360e033ffb48d2",
        )
        self.assertEqual(
            xpc_canvas.match_xpc_canvas_project_id(
                "https://aigc.xinpianchang.com/canvas/view/6b12d0219d0656aabf360e033ffb48d2/"
            ),
            "6b12d0219d0656aabf360e033ffb48d2",
        )
        self.assertIsNone(
            xpc_canvas.match_xpc_canvas_project_id("https://www.xinpianchang.com/a12345678")
        )

    def test_resolve_xpc_s3_and_node_media(self):
        self.assertEqual(
            xpc_canvas.resolve_xpc_s3_url(
                "s3://ucloud@cn-bj/ai-image-video/prod/abc/preview_abc.png"
            ),
            "https://uc-aigc5.xpccdn.com/prod/abc/preview_abc.png",
        )

        # Prod image prefers unsigned uc-aigc5 PNG over uc-aigc-w5 WebP thumbnail
        prod_img_node = {
            "id": "node_upload_1",
            "type": "upload-node",
            "data": {
                "source_list": [
                    {
                        "width": 1456,
                        "height": 816,
                        "preview_image_s3_url": "s3://ucloud@cn-bj/ai-image-video/prod/u1/preview_u1.png",
                        "preview_image": "https://uc-aigc-w5.xpccdn.com/prod/u1/preview_u1.png?iopstyle=cover_webp_80_800",
                    }
                ]
            },
        }
        info_img = xpc_canvas.resolve_xpc_node_media(prod_img_node)
        self.assertEqual(info_img["media_type"], "image")
        self.assertEqual(info_img["media_url"], "https://uc-aigc5.xpccdn.com/prod/u1/preview_u1.png")
        self.assertFalse(info_img["is_grid_split_cell"])

        # Tmp grid_split image preserves fresh UCloudPublicKey presigned URL
        signed_tmp = "https://uc-aigc5.xpccdn.com/tmp/image/cell.jpg?UCloudPublicKey=k&Expires=1999999999&Signature=s"
        grid_node = {
            "id": "node_grid_split_abc_0",
            "type": "upload-node",
            "data": {
                "source_list": [
                    {
                        "s3_url": "s3://ucloud@cn-bj/ai-image-video/tmp/image/cell.jpg",
                        "preview_image": signed_tmp,
                    }
                ]
            },
        }
        info_grid = xpc_canvas.resolve_xpc_node_media(grid_node)
        self.assertTrue(info_grid["is_grid_split_cell"])
        self.assertEqual(info_grid["media_url"], signed_tmp)

        # Clip video node preserves fresh UCloudPublicKey presigned MP4
        signed_clip = "https://uc-aigc5.xpccdn.com/tmp/video/clip.mp4?UCloudPublicKey=k&Expires=1999999999&Signature=s"
        clip_node = {
            "id": "node_clip_video_1",
            "type": "clip-video-node",
            "data": {
                "params": {"poster": "https://uc-aigc5.xpccdn.com/prod/v1/snapshot_v1_0.jpg"},
                "source_list": [
                    {
                        "preview_video": signed_clip,
                        "preview_video_s3_url": "s3://ucloud@cn-bj/ai-image-video/tmp/video/clip.mp4",
                    }
                ],
            },
        }
        info_clip = xpc_canvas.resolve_xpc_node_media(clip_node)
        self.assertEqual(info_clip["media_type"], "video")
        self.assertEqual(info_clip["media_url"], signed_clip)

    def test_build_dag_and_render_markdown(self):
        tree_nodes = {
            "nodes": [
                {"id": "g1", "type": "group", "data": {"label": "分组 1", "generate_type": "group"}},
                {
                    "id": "u1",
                    "type": "upload-node",
                    "parentId": "g1",
                    "data": {
                        "label": "场景锚点",
                        "generate_type": "upload_image",
                        "source_list": [
                            {
                                "preview_image_s3_url": "s3://ucloud@cn-bj/ai-image-video/prod/p1/preview_p1.png"
                            }
                        ],
                    },
                },
                {
                    "id": "img1",
                    "type": "image-node",
                    "parentId": "g1",
                    "data": {
                        "label": "生成图片 1",
                        "generate_type": "image_to_image",
                        "prompt": "生成9宫格特写图",
                        "params": {
                            "vendor": "uc_nano_banana",
                            "model": "uc_gemini-3-pro-image-preview",
                            "aspect_ratio": "16:9",
                            "resolution": "1K",
                        },
                        "source_list": [
                            {
                                "s3_url": "s3://ucloud@cn-bj/ai-image-video/prod/i1/preview_i1.png"
                            }
                        ],
                    },
                },
                {
                    "id": "vid1",
                    "type": "video-node",
                    "parentId": "g1",
                    "data": {
                        "label": "生成视频 1",
                        "generate_type": "image_to_video",
                        "prompt": "0-3s中景 3-5s特写",
                        "params": {
                            "vendor": "doubao",
                            "model": "ep-test",
                            "mode": "almighty",
                            "duration": "5s",
                            "resolution": "480P",
                            "generate_audio": 1,
                            "image_s3_urls": ["s3://ucloud@cn-bj/ai-image-video/prod/p1/preview_p1.png"],
                        },
                        "source_list": [
                            {
                                "duration": 5.05,
                                "preview_video_s3_url": "s3://ucloud@cn-bj/ai-image-video/prod/v1/preview_v1.mp4",
                            }
                        ],
                    },
                },
                {
                    "id": "clip1",
                    "type": "clip-video-node",
                    "parentId": "g1",
                    "data": {
                        "label": "视频剪裁 1",
                        "generate_type": "clip_video",
                        "params": {"startSec": 2.0, "endSec": 5.0, "duration": 3.0},
                        "source_list": [{"preview_video": "https://uc-aigc5.xpccdn.com/tmp/video/c.mp4?UCloudPublicKey=1"}],
                    },
                },
            ],
            "edges": [
                {"id": "e1", "source": "u1", "target": "img1"},
                {"id": "e2", "source": "u1", "target": "vid1"},
                {"id": "e3", "source": "vid1", "target": "clip1"},
            ],
        }
        snapshot = {
            "project_id": "6b12d0219d0656aabf360e033ffb48d2",
            "public_snapshot_id": "9392",
            "source_version": 735,
            "synced_at": "2026-09-24T12:33:34",
            "name": "测试画布",
            "user_id": 42,
            "tree_nodes": json.dumps(tree_nodes, ensure_ascii=False),
            "work": {
                "title": "测试画布",
                "media_type": "video",
                "media_duration": 61.65,
                "media_preview_s3_url": "s3://ucloud@cn-bj/ai-image-video/prod/m1/preview_m1.mp4",
            },
        }
        publication = {"user_info": {"username": "小眠", "occupation": "导演"}}
        dag = xpc_canvas.build_xpc_canvas_dag(
            "6b12d0219d0656aabf360e033ffb48d2",
            "https://aigc.xinpianchang.com/canvas/view/public-6b12d0219d0656aabf360e033ffb48d2",
            snapshot,
            publication,
        )
        self.assertEqual(dag["summary"]["total_nodes"], 5)
        self.assertEqual(dag["summary"]["total_edges"], 3)
        self.assertEqual(dag["summary"]["clip_trim_summary"]["avg_start_offset_sec"], 2.0)
        self.assertEqual(
            dag["work"]["master_video_url"],
            "https://uc-aigc5.xpccdn.com/prod/m1/preview_m1.mp4",
        )
        md = xpc_canvas.render_xpc_canvas_markdown(dag)
        self.assertIn("# 测试画布（Shotlab AI 画布拆解清单）", md)
        self.assertIn("生成9宫格特写图", md)
        self.assertIn("0-3s中景 3-5s特写", md)


if __name__ == "__main__":
    unittest.main()
