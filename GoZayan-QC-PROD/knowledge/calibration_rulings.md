// =============================================================================
// QA calibration rulings
//
// How GoZayaan's human QA team applies the scorecard in practice. Add a
// ruling every time the QA team disagrees with the AI for a reason that will
// come up again (use GET /qc/reports/calibration to find the disagreements).
// One short rule per bullet. Say WHICH criterion and WHICH score.
//
// Lines starting with // are not sent to the AI.
//
// The rulings below were inferred from the first 6 human-scored calls
// (QC sheet of 1 Nov 2025). Confirm each with the GoZayaan QA team.
// =============================================================================

# General
- GoZayaan QA is strict. Good means there is genuinely nothing to coach on that criterion. When in doubt between Good and Average, look for a concrete fault; if you can quote one, it is Average.
- There is no N/A. A criterion that did not come up in the call (e.g. no escalation needed) is Good.

# Greeting Opening/Ending
- GoZayaan QA is lenient here: salutation + GoZayaan at the start and a polite closing = Good, even if the agent's own name or the "anything else?" question is missing.

# Active Listening
- Asking the customer for something they already clearly said (e.g. asking "flight or hotel booking?" right after the customer said it was a hotel booking, or asking again what the hotel told them after they explained it) = Bad.

# Product/Service Knowledge
- Stating something as fact without checking (e.g. "Ramada will cost about the same as Sea Pearl" without looking it up) = Bad.
- Not checking information that was available and that the customer asked for (e.g. not searching the flight to give an approximate infant fare) = Average.

# Solution Explanation
- Refund / cancellation follow-up: if the agent tells the customer to reply "I confirm / I agree" to the quotation email and says the refund will then be initiated / reach their account, but NEVER tells the customer the refundable amount, that is the wrong process = Solution Explanation Bad, First Contact Resolution Bad, Escalation Average. (Correct: once the customer confirms, the team cross-checks with the airline and shares the refundable tax amount in a quotation; the ticket is cancelled only after final confirmation.)
- Explaining any other process step incorrectly = Bad.
- Leaving out an amount / estimate the customer asked for = Average.

# No Assistance
- A long hold (about 1.5 minutes or more), or repeated holds, after which the agent comes back without a clear answer = Average.
- Holds to search flights / availability that end with a clear answer are fine (Good).

# Politeness and Empathy
- Giving excuses for holds (e.g. "network problem") or not acknowledging a stressful situation (missed flight, cancellation) = Average.

# Language Proficiency
- Mispronouncing common English / Arabic words used on the call (e.g. "ear astra" for Air Astra, "transfer", "package", the salutation "Assalamu Alaikum", a hotel name) = Bad, even if everything else in the call was good.
- Judge pronunciation from voice.pronunciation_check "said_as", NOT from its mispronounced flag: GoZayaan QA is stricter than a general listener. Words QA has counted as mispronounced so far: "package" said as "pakej", "Air Astra" said as "ear/er astra", "transfer", "Assalamu Alaikum". Two or more such words = Bad; one = Average.
- A lethargic, low-energy voice = Bad.
- A habitual filler phrase, e.g. saying "চেক করছি" while still talking and not actually checking = Average.

# First Contact Resolution
- The customer will have to come back because the agent explained a wrong process = Bad.
- The customer did not get an amount / estimate they asked for, or the outcome is still pending with the internal team = Average.

# Escalation
- The agent should have checked with / escalated to the internal team (e.g. the refund amount was missing from the quotation) and instead gave the customer an answer on their own = Average.

# QA Satisfaction
// Set in code from the other 9 criteria (rubric.yaml: qa_satisfaction_rule):
// all Good -> Good; total >= 7.5 -> Average; otherwise Bad.
- Give your overall view of the call in the reason; the rating is calculated from the other nine.
