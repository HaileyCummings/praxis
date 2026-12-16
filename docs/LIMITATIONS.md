## Motion
- Pose estimation used the smaller bundled MediaPipe model (complexity 1). The larger model could not be downloaded from the build environment.
- All angles are 2D, in the image plane, from one camera view. They are not calibrated biomechanics. There are no speed, force, 3D or injury claims.
- Movement phases come from a rule on wrist height. They are approximate, not coach-labeled, and are withheld when the evidence is weak (the behind-view clip).
- The reference comparison uses a hypothetical reference (trunk angle held at its address value). It is not a coaching standard.
- Two clips from one creator are not a validation set.

## Culinary
- Image measurements are classical computer vision with uncalibrated thresholds. Nothing is validated against coach judgments.
- Praxis never infers doneness, internal temperature or food safety from a photo.
- Model captions and feedback were generated offline and are replayed. The small instruction model failed most validator checks and its text is never shown as feedback.

## Retrieval
- The evaluation set is 60 queries written by the same author as the 20 criteria. It is small and not independent.
- The served neural model is an int8 copy of all-MiniLM-L6-v2; it differs slightly from the full-precision model (cosine 0.988 or higher on 21 texts).

## Media
- Photos and clips are under the Pexels License. Pexels does not state subject age; "adult" is a visual judgment. The license bars implying endorsement and reselling unaltered copies.
- Coach decisions on curated records are synthetic test data.

## Hosting
- Free Render web service: about 50 seconds to wake after 15 idle minutes, 512 MB of memory.
- The free Render database expires on January 14, 2027 and must be recreated.
- Benchmarks were measured on the build machine, not on Render.
- The interactive API page at `/docs` loads Swagger UI from the jsDelivr CDN, so opening it makes third-party requests. The application pages make none. The same contract is available as `/openapi.json`.
- There is no narrated recording; the script needs Hailey's voice.

## Officiate and Automotive
- Both new domains are preprocessed. Pose landmarks (gymnastics) and feature tracks (automotive) were computed offline; the deployed app imports them and never decodes video for analysis.
- Officiate: one clip, one camera that moves slightly. Angles are 2D image-plane estimates. The left side of the body is often hidden by the apparatus, so left-side coverage is 20 to 49 percent and those frames are omitted, not filled. The observation rules are fixed thresholds, not a judging standard. There is no score, deduction or ruling, and no FIG, IOC or LA28 affiliation.
- Automotive: one NHTSA test, one fixed camera. Measurements are in image pixels; there is no calibration, so no meters, speed or force. The tracker loses most points at barrier contact (120 started, 15 remained) because the approach moves about 48 px per frame. Points off the rigid fit are candidates for review, not a deformation measurement. About half of tracked points agree with the dominant rigid fit even before impact.
- No finite element ingestion exists. It is a roadmap item only. No comparison view is shown because only one automotive clip exists.
- The domain criteria are written for Praxis. They are not official rules or safety standards.
