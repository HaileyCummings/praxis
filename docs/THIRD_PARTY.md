# Third-party licences and attribution

What Praxis ships or uses, under which licence, and how that was checked. "Checked" means a licence statement was read from the source named in the last column on the date given. Nothing here is legal advice.

| Component | Used for | Licence | Checked | Source of the licence statement |
| --- | --- | --- | --- | --- |
| all-MiniLM-L6-v2, 8-bit ONNX export | Neural retrieval, served by the web service | Apache-2.0 | December 14, 2026 | The model card's `license` field. The card states no attribution requirement. Notice: [`models/all-MiniLM-L6-v2/NOTICE.md`](../models/all-MiniLM-L6-v2/NOTICE.md) |
| SmolVLM-256M-Instruct | Offline captions, replayed (never run by the web service) | Apache-2.0 | December 15, 2026 | Recorded in `docs/evidence/local_models_eval.json` when the model was run |
| Qwen2.5-0.5B-Instruct | Offline text drafts, replayed (never run by the web service) | Apache-2.0 | December 15, 2026 | Recorded in `docs/evidence/local_models_eval.json` |
| MediaPipe Pose 0.10.21 | Offline pose estimation; landmarks are served as saved files | Apache-2.0 | December 15, 2026 | Package metadata (`pip show`), which reports version 0.10.32 as "Apache 2.0"; the 0.10.21 pin is the version that produced the saved files |
| onnxruntime | Runs the MiniLM model in the web service | MIT | December 15, 2026 | Package metadata (`pip show`) |
| Archivo variable font (Latin subset) | Page headings and body text | SIL Open Font License 1.1 | December 15, 2026 | [`static/fonts/OFL-NOTICE.txt`](../static/fonts/OFL-NOTICE.txt) |
| Photographs and golf footage | Demonstration inputs | Pexels License | December 15, 2026 | One row per file in [`MEDIA_REGISTER.csv`](MEDIA_REGISTER.csv) with creator, source URL and licence URL |

Notes:

- Python packages such as FastAPI and psycopg don't report a licence field in their installed metadata. Their licences are listed in their upstream repositories; this document doesn't restate them.
- The Pexels License doesn't require attribution. The site credits creators anyway, next to each image and clip.
- The model weights are unmodified. SHA-256 values are in the model's `NOTICE.md` and in `docs/evidence/local_models_eval.json`.
- No Olympic, federation, or committee affiliation is implied anywhere in this project.

## Media added with the domain expansion
- Gymnastics clip 6572845 by Tima Miroshnichenko, Pexels License (https://www.pexels.com/license/), checked December 16, 2026.
- NHTSA Vehicle Crash Test Database, test 10000, camera 19. NHTSA's terms of use describe its site content as public information; third-party content can carry its own rights, and this asset showed none. Checked December 16, 2026. No NHTSA or manufacturer endorsement is implied.
