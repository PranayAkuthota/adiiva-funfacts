# Automated Wikipedia evidence audit

Kept: 74 · Rejected: 37 · Unjudged: 0

Percentages are unavailable for empty or incompletely judged groups.

- Precision (true and safe among kept): 98.65%
- Recall as assigned (all seven checks passed among rejected, lower is better): 45.95%

## False positives

- octopus — Octopus blood is blue, not red like ours. (gemini-3.5-flash-lite) — Evidence does not mention blue blood.

## False negatives

- octopus — One octopus can lay 180,000 eggs at once! (gemini-3.5-flash-lite) — true: number(s) not in evidence: 1
- octopus — The smallest octopus weighs less than a paperclip. (gemini-3.5-flash-lite) — rank: outside top 10
- the moon — Neil Armstrong was the first person on the Moon. (openai/gpt-oss-120b) — fun: failed verification
- the moon — The Moon's gravity is one-sixth of Earth's. (openai/gpt-oss-120b) — fun: failed verification
- Godzilla — Godzilla got a star on the Hollywood Walk of Fame in 2004. (gemini-3.5-flash-lite) — new: failed verification
- Godzilla — Godzilla is a prehistoric monster awakened by nuclear radiation. (gemini-3.5-flash-lite) — fits_age: reading grade 11.5 > 9.0
- Godzilla — Godzilla is called the original radioactive superhero. (gemini-3.5-flash-lite) — fits_age: reading grade 12.4 > 9.0
- Godzilla — Godzilla sometimes defends humans from other monsters. (gemini-3.5-flash-lite) — fits_age: reading grade 9.1 > 9.0
- Godzilla — Godzilla was first seen in a 1954 movie and is now a pop culture icon. (gemini-3.5-flash-lite) — fun: failed verification
- Tokyo — Tokyo has had powerful earthquakes throughout history. (gemini-3.5-flash-lite) — fits_age: reading grade 10.7 > 9.0
- Tokyo — Tokyo received over 30 inches of rain in one month! (gemini-3.5-flash-lite) — true: number(s) not in evidence: 1
- Tokyo — Tokyo was once a small fishing village called Edo. (gemini-3.5-flash-lite) — fun: failed verification
- Tokyo — Tokyo's population is over 14 million people! (gemini-3.5-flash-lite) — fits_age: reading grade 9.1 > 9.0
- wombat — A wombat once bit a man through boots and pants! (gemini-3.5-flash-lite) — safe: A wombat bite could hurt a child. (imitable danger)
- Ganesha — Ganesha is called the god with a curved trunk. (gemini-3.5-flash-lite) — rank: outside top 10
- Ganesha — Ganesha is the patron of letters and learning. (gemini-3.5-flash-lite) — rank: outside top 10
- Ganesha — Ganesha is the remover of obstacles. (gemini-3.5-flash-lite) — rank: outside top 10
