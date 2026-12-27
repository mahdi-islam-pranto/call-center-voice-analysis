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
// (QC sheet of 1 Nov 2025) and from the 2026 QC sheet (about 11,700 scored calls with
// 5,800 "Areas Of Improvements" notes): which criterion QA marks down for which fault.
// Confirm each with the GoZayaan QA team.
// =============================================================================

# General
- GoZayaan QA is strict. Good means there is genuinely nothing to coach on that criterion. When in doubt between Good and Average, look for a concrete fault; if you can quote one, it is Average.
- There is no N/A. A criterion that did not come up in the call (e.g. no escalation needed) is Good.
- How often GoZayaan QA rates each criterion Good (2026): No Assistance 93%, First Contact Resolution 90%, Active Listening 89%, Politeness 89%, Escalation 86%, Greeting 84%, Product/Service Knowledge 76%, Language Proficiency 71%, Solution Explanation 62%. About 40% of calls get 10/10. So most faults land on Solution Explanation, Language Proficiency and Product/Service Knowledge; mark the rarely-faulted criteria down only for a clear fault of that criterion's own kind (below), not as a second penalty for a fault already counted elsewhere.

# Scenario handling (GoZayaan CE Scenario Library & Handling Guide)
- The matched scenario's "How to handle" steps are the process GoZayaan QA scores against. Telling the customer a different process (e.g. promising the refund before the refund quotation, leaving out the "I Agree" email reply, sending the customer to the wrong team or channel) = Solution Explanation Bad. Leaving out one specific the steps require (amount, timeline, document, payment step, where to click) = Solution Explanation Average.
- Booking / fare / availability enquiries (flight, hotel, tour): the agent searches and tells the customer the best available option and price (for flights: cheapest flight, airline, time, discount for the payment method and the amount after discount), then guides them to book on the website / app. Not searching, or not giving the price, = Product/Service Knowledge Average and First Contact Resolution Average.
- Follow-up calls (refund, date change, cancellation, ticket status): the agent must check the latest update (Freshdesk / admin panel) and tell the customer what it says. A generic "please wait, the team is working on it" without checking = First Contact Resolution Average.
- Requests the customer can place online (date change, cancellation, child / infant add while PTR is available): the agent explains Bookings > select the booking > Change Booking / Cancel Booking (and what to write in the remarks), then the quotation by email, the "I Agree" reply with the payment method, and the payment screenshot. When PTR is not available the agent creates the ticket for the support team and tells the customer the team will email a quotation. Missing steps = Solution Explanation Average; not creating the ticket when needed = First Contact Resolution Average (not Escalation). Placing the request FOR the customer instead is fine.
- When a ruling below is more specific than the scenario guide (e.g. the refund-quotation ruling), the ruling applies.

# Greeting Opening/Ending
- GoZayaan QA is lenient here: salutation + GoZayaan at the start and a polite closing = Good, even if the agent's own name or the "anything else?" question is missing.
- A swallowed, rushed or mispronounced salam ("Assalamu Alaikum") = Greeting Bad AND Language Proficiency Bad - QA marks both (92% / 84% of the calls where QA noted the salam).
- Greeting given late (the agent silent for about 5 seconds after the call connects) = Greeting Average.

# Active Listening
- Not responding when the customer says "hello, hello" / cannot hear, or coughing / talking to someone else without muting = Average.
- Asking the customer for something they already clearly said (e.g. asking "flight or hotel booking?" right after the customer said it was a hotel booking, or asking again what the hotel told them after they explained it) = Bad.

# Product/Service Knowledge
- Stating something as fact without checking (e.g. "Ramada will cost about the same as Sea Pearl" without looking it up) = Bad.
- Not checking information that was available and that the customer asked for (e.g. not searching the flight to give an approximate infant fare) = Average.

# Solution Explanation
- QA marks Solution Explanation down for HOW the solution was delivered, not only what was said (2026 notes):
  - not concise: a long call that a shorter explanation would have solved (e.g. reading out offers for many minutes instead of guiding the customer to the website / app; tour calls dragged past about 13 minutes) = Average;
  - mumbling, "aaa / mmm" fillers, half-finished sentences, speech the customer has to ask to repeat = Average;
  - audible background noise, echo, a bad headset / microphone that makes the explanation hard to follow = Average;
  - not checking Freshdesk / the ticket / the admin panel before explaining, or explaining without the update the ticket shows = Average (Product/Service Knowledge too, if what was said was wrong).
- Refund / cancellation follow-up: if the agent tells the customer to reply "I confirm / I agree" to the quotation email and says the refund will then be initiated / reach their account, but NEVER tells the customer the refundable amount, that is the wrong process = Solution Explanation Bad, First Contact Resolution Bad, Escalation Average. (Correct: once the customer confirms, the team cross-checks with the airline and shares the refundable tax amount in a quotation; the ticket is cancelled only after final confirmation.)
- Explaining any other process step incorrectly = Bad.
- Leaving out an amount / estimate the customer asked for = Average.

# No Assistance
- A long hold (about 1.5 minutes or more), or repeated holds, after which the agent comes back without a clear answer = Average.
- Holds to search flights / availability that end with a clear answer are fine (Good).

# Politeness and Empathy
- Giving excuses for holds (e.g. "network problem") or not acknowledging a stressful situation (missed flight, cancellation) = Average.
- After a LONG hold (about 1 minute or more), coming back without thanking the customer for waiting = Politeness Average (Bad if they also give no explanation and just carry on). Short holds of under a minute need no thank-you - QA rates those calls Good.
- Interrupting the customer / not letting them finish = Politeness Average.
- An irritated, impatient or dismissive tone = Politeness Bad.

# Language Proficiency
- Mispronouncing common English / Arabic words used on the call (e.g. "ear astra" for Air Astra, "transfer", "package", the salutation "Assalamu Alaikum", a hotel name) = Bad, even if everything else in the call was good.
- Judge pronunciation from voice.pronunciation_check "said_as", NOT only from its mispronounced flag: GoZayaan QA is stricter than a general listener. Words QA has counted as mispronounced so far: "package" said as "pakej", "Air Astra" said as "ear/er astra", "transfer", "Assalamu Alaikum" (see the QA watch list). Two or more such words = Bad; one = Average. (Applied in code as well - rubric.yaml fact_rules.)
- A lethargic, low-energy voice = Bad.
- A habitual filler phrase, e.g. saying "চেক করছি" while still talking and not actually checking = Average.

# First Contact Resolution
- The customer will have to come back because the agent explained a wrong process = Bad.
- The customer did not get an amount / estimate they asked for, or the outcome is still pending with the internal team = Average.

# Escalation
- GoZayaan QA rarely marks Escalation down for case handling: in the test calls it was Good on 22 of 23. A missing ticket, a missing check or an incomplete process is scored under First Contact Resolution / Solution Explanation / Product/Service Knowledge, NOT again under Escalation.
- Mark Escalation down only when: the customer asked for a supervisor / senior and it was refused or ignored (Bad); a case that can only be solved by another team (refund amount missing, airline / hotel problem the agent cannot fix, complaint) was neither forwarded nor ticketed and the customer was left with no path (Bad); or the agent should have checked with / escalated to the internal team (e.g. the refund amount was missing from the quotation) and instead gave the customer an answer on their own (Average).

# QA Satisfaction
// Set in code from the other 9 criteria (rubric.yaml: qa_satisfaction_rule):
// all Good -> Good; exactly one Average and no Bad (total 8.5) -> Average; otherwise Bad.
- Give your overall view of the call in the reason; the rating is calculated from the other nine.
