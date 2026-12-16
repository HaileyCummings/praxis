"""Curated rubric criteria. Written for this project (no third-party text), so the licence is
simply the repository's. Thresholds in app/assessment.py are uncalibrated heuristics, not
culinary-school or coaching standards."""
LICENSE = "Original text written for Praxis; MIT"

RUBRICS = {
    ("culinary", 1): ("Pan-seared protein plating, v1", [
        ("culinary-v1#browning", "Browning and crust",
         "A well seared surface shows even golden to deep brown colour across most of the visible protein. Pale, grey surfaces indicate under-searing; large black or very dark areas indicate burning."),
        ("culinary-v1#evenness", "Colour evenness",
         "Browning should be consistent across the surface. Patchy colour with large pale and dark regions suggests uneven heat or pan contact."),
        ("culinary-v1#focus", "Evidence quality: focus",
         "A photograph must be sharp enough to judge surface texture. A blurred image cannot support a judgement about crust or texture."),
        ("culinary-v1#exposure", "Evidence quality: exposure",
         "Very dark or washed-out photographs hide colour. When exposure is outside a usable range the assessment should abstain rather than guess."),
        ("culinary-v1#plating", "Plating and composition",
         "The plate should show a deliberate arrangement with the main component clearly visible and clean plate edges."),
        ("culinary-v1#seasoning", "Seasoning evidence",
         "Seasoning cannot be judged from a photograph alone. A reviewer should taste or read the cook's notes; an image-only assessment must not claim a seasoning grade."),
    ]),
    ("golf", 1): ("Golf swing review, v1 (2D)", [
        ("golf-v1#elbow", "Lead elbow angle",
         "The elbow joint angle measured in the image plane through the swing. Two-dimensional estimates depend on camera angle and are not calibrated biomechanics."),
        ("golf-v1#knee", "Knee flexion",
         "Knee flexion angle in the image plane, tracked over time. Compare only against a coach-approved reference filmed from a similar camera position."),
        ("golf-v1#occlusion", "Occlusion and confidence",
         "When a landmark is occluded or low confidence the metric is dropped, not interpolated. Gaps are reported to the coach."),
        ("golf-v1#reference", "Reference comparison",
         "A swing is compared to a reference that a coach has approved. The comparison reports differences in angle over normalised time and makes no claim about speed, force or injury risk."),
    ]),
    ("track", 1): ("Track start review, v1 (planned)", [
        ("track-v1#start", "Block start posture",
         "Planned. Track analysis is not implemented in this prototype; this rubric exists to show the multi-domain schema."),
    ]),
}
