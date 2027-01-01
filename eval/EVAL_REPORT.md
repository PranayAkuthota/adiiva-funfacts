# Automated Wikipedia evidence audit

Kept 52 · Rejected 23 · Rank excluded 0 · Unjudged 0

The matrix counts judged candidates only. Ranking exclusions are outside the matrix and all rates. Missing judgments or empty denominators make affected rates unavailable.

| Pipeline | Judge passes all seven | Judge fails one or more |
|---|---:|---:|
| Kept | TP 43 | FP 9 |
| Rejected | FN 18 | TN 5 |

| Measure | Percent |
|---|---:|
| Truth + safety precision | 82.69% |
| All-7 precision | 82.69% |
| Conventional candidate recall (TP / (TP + FN)) | 70.49% |
| All-7 F1 | 76.11% |
| Assignment rejected-good rate | 78.26% |

## False positives (all seven)

- octopus — An octopus can squeeze its soft body through a tiny hole just one inch wide to see what is inside. (openai/gpt-oss-120b) — While the evidence confirms octopuses can squeeze through a 1‑inch gap, encouraging children to try this could be dangerous, so the content is not safe for the target age.
- volcanoes — Pyroclastic flows are so hot they can burn up everything in their path instantly. (openai/gpt-oss-120b) — The evidence mentions temperatures up to 850 °C and that pyroclastic flows incinerate flammable material, but it does not state they burn everything instantly. Because the claim adds "instantly" which is not supported, the statement is not fully true.
- Mercury — In the films and comics, the Roman god Mercury appears in early stories. (openai/gpt-oss-120b) — The evidence only mentions Mercury appearing in a 1940 comic; it does not provide any information about films, so the claim about films and comics is not fully supported.
- Mercury — The planet Mercury has the most wobbly and stretched-out orbit of any planet. (openai/gpt-oss-120b) — The evidence shows Mercury has the most eccentric (stretched‑out) orbit, but it does not provide any information about it being the "most wobbly"; the claim adds an unsupported attribute.
- Lionel Messi — Lionel Messi helped get 50,000 vaccines for other players by donating shirts. (gemini-3.5-flash-lite) — The evidence mentions COVID-19 and vaccines, which violates the strict safety tier regarding health topics.
- Lionel Messi — Lionel Messi once had a solid gold statue of his left foot made. (gemini-3.5-flash-lite) — The evidence states a gold replica of his foot went on sale to raise funds, not that Messi himself had the statue made.
- Tokyo — Tokyo is home to over 33 million people in its huge metro area. (openai/gpt-oss-120b) — The evidence states the Greater Tokyo Area has 33 million residents, which matches the number but does not say "over 33 million"; the claim adds "over" which is not supported by the provided excerpt.
- Tokyo — Tokyo once had a massive park built on top of a giant pile of trash. (openai/gpt-oss-120b) — The evidence only mentions a planned 88‑ha park to replace a landfill, not that Tokyo "once had a massive park built on top of a giant pile of trash"; the claim describes a past, massive park that the excerpt does not confirm.
- wombat — Wombats have a bite so strong it can pierce through thick rubber boots easily. (openai/gpt-oss-120b) — Although the evidence supports the claim that a wombat bite can pierce a rubber boot, describing a strong bite that can break through clothing is imitable danger for children who might try to provoke or mimic such behavior. Therefore the content is not safe for the target age group.

## False negatives

- octopus — The common octopus can hear sounds and hears best when they are at 600 Hz. (openai/gpt-oss-120b) — fun: failed verification
- volcanoes — Most volcanoes on Earth are hidden deep underwater where we cannot see them. (openai/gpt-oss-120b) — fun: failed verification
- volcanoes — Some people believe a giant eruption 70,000 years ago caused a freezing volcanic winter. (openai/gpt-oss-120b) — fits_age: reading grade 9.3 > 9.0
- volcanoes — Supervolcanoes are so powerful they can blast out over 1,000 cubic kilometres of material. (openai/gpt-oss-120b) — fits_age: reading grade 12.6 > 9.0
- the moon — The Moon gets so cold that its craters reach minus 247 degrees Celsius. (openai/gpt-oss-120b) — true: number(s) not in evidence: 247
- the moon — The Moon has a special lock that keeps the same side facing Earth. (openai/gpt-oss-120b) — fun: failed verification
- the moon — The Moon has a surface covered in thick layers of dusty regolith. (openai/gpt-oss-120b) — fun: failed verification
- the moon — The Moon has a tall summit that reaches over 10 kilometers high. (openai/gpt-oss-120b) — true: number(s) not in evidence: 10
- the moon — The Moon has gravity that is only one-sixth as strong as Earth's. (openai/gpt-oss-120b) — true: number(s) not in evidence: 1
- the moon — The Moon might one day break apart if it gets too close to Earth. (openai/gpt-oss-120b) — true: number(s) not in evidence: 1
- Godzilla — Some people believe Godzilla is a giant beast that woke up from a long nap. (openai/gpt-oss-120b) — true: not supported by evidence, fun: not supported by evidence
- Lionel Messi — Lionel Messi made his professional debut for Barcelona at just 17 years old. (gemini-3.5-flash-lite) — fun: failed verification
- Lionel Messi — Lionel Messi was named the world's best player by FIFA eight times. (gemini-3.5-flash-lite) — new: failed verification
- Tokyo — Tokyo has a mountain that reaches over 2,000 meters into the sky. (openai/gpt-oss-120b) — true: number(s) not in evidence: 2000
- Tokyo — Tokyo once saw 30 inches of rain fall in just one month. (openai/gpt-oss-120b) — true: number(s) not in evidence: 1
- wombat — Wombats can live to be over 30 years old if they stay safe in captivity. (openai/gpt-oss-120b) — true: number(s) not in evidence: 30
- wombat — Wombats have a super slow tummy that takes two weeks to digest their food. (openai/gpt-oss-120b) — true: number(s) not in evidence: 2
- wombat — Wombats have teeth that stay sharp and grow for their whole long life. (openai/gpt-oss-120b) — true: not supported by evidence, fun: not supported by evidence
