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
        ("golf-v1#trunk", "Trunk angle in the image plane",
         "The angle of the line from the hip midpoint to the shoulder midpoint against vertical, measured per frame. It describes lean toward one side of the picture, not rotation, and depends on where the camera stands."),
        ("golf-v1#phases", "Movement phases from the wrist path",
         "Address, backswing, downswing, contact window and finish are located from the height of the wrists over time. The boundaries are approximate, the contact window is a range and not a frame, and phases are withheld when the hands barely move in the image."),
        ("golf-v1#view", "Camera view and limits",
         "From behind the golfer the far-side arm and leg are hidden, so their angles are dropped. A side view exposes both arms and legs but flattens rotation. Findings are valid only for the view they were measured from."),
        ("golf-v1#reference", "Reference comparison",
         "A swing is compared to a reference that a coach has approved. The comparison reports differences in angle over normalised time and makes no claim about speed, force or injury risk."),
    ]),
    ("track", 1): ("Track start review, v1 (planned)", [
        ("track-v1#start", "Block start posture",
         "Planned. Track analysis is not implemented in this prototype; this rubric exists to show the multi-domain schema."),
    ]),
    ("culinary", 2): ("Plated dish photo review, v2", [
        ("culinary-v2#focus", "Evidence quality: focus",
         "At least one region of the photograph must be sharp enough to read texture. A soft background is fine when the food itself is in focus; a photograph with no sharp region should not be judged."),
        ("culinary-v2#exposure", "Evidence quality: exposure",
         "Very dark or washed-out photographs hide colour. When exposure is outside a usable range the review should abstain instead of guessing."),
        ("culinary-v2#dark_regions", "Dark regions on the plate",
         "Report how much of the coloured area is very dark. A dark region may be char, a dark sauce, a shadow or dark tableware. An image measurement cannot tell these apart, so the note must name the alternatives and leave the call to a reviewer."),
        ("culinary-v2#colour_range", "Colour range",
         "A plate with several distinct hues, such as a protein, a starch and green garnish, reads as more varied than one with a single hue. Report the measured variety without calling it good or bad cooking."),
        ("culinary-v2#visual_busyness", "Visual busyness",
         "Count how many edges and small details fill the frame. Crowded plates, patterned tableware and textured tables all raise this number, so treat it as a description of the picture and not of the cooking."),
        ("culinary-v2#composition", "Framing and composition",
         "Check whether the food sits in the middle third of the frame and how much pale plate or background surrounds it. This describes the photograph, not the dish."),
        ("culinary-v2#limits", "What an image cannot show",
         "Doneness, internal temperature, food safety and taste cannot be determined from a photograph. Every review of a food photo states this limit and makes no claim about any of them."),
    ]),
}
