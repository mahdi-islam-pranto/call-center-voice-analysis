# GoZayaan Call QC: Questions for the QA Team

**For:** GoZayaan's QA team and QA lead
**Purpose:** help the AI score calls the way your QA team does

---

## Why we are asking

The AI now scores call recordings on your 10-criteria QC sheet (Good = 1, Average = 0.5, Bad = 0).
To build it, we used:

- your QC sheet's **column names and questions**,
- **6 calls** your QA scored on 1 Nov 2025 (evaluator: Tanha), with the remarks written on them,
- your **agent knowledge base**.

Six calls aren't much, so we had to **guess** many of the rules: what makes a criterion Average
rather than Bad, which call types exist, the greeting script, when to escalate, and so on. This document
lists every guess, so that you can confirm or correct it. Your answers become the AI's scoring rules.

## How to answer

- Answer under each question, after **Answer:**. A short answer is fine.
- For each **"Our current rule"**, tick ✅ *Correct* or write what it should be.
- **Examples help most.** "If the agent says X, we give Average because Y" teaches the AI more than a general description.
- If something depends on the situation, tell us what it depends on.
- Skip anything you are unsure about and mark it **"discuss"**. We can go through it on a call.
- Time needed: about 1-2 hours. Parts 1 and 2 are the most important.

---

## Part 1: Material we need from you

These matter more than any answer below. The AI is tested by comparing its scores with yours on real calls.

| # | What | Why | Status |
|---|---|---|---|
| 1.1 | **Past QC sheets** (as many months as possible) **with the matching call recordings** | We test the AI on calls your QA has already scored. Aim for at least **50-100 calls**, mixing good and weak calls and different call types | ☐ |
| 1.2 | **Your QA guideline / scoring guide**, if one exists (training slides, QA handbook, calibration notes) | It may already answer many questions below | ☐ |
| 1.3 | **The official list of call types** used in the "Call Type" column | See Part 4 | ☐ |
| 1.4 | **Standard scripts**: inbound opening/closing, **outbound** opening/closing, hold script, transfer script | See Part 5 | ☐ |
| 1.5 | **Escalation matrix**: which issue goes to which team, and how fast the customer must be updated | See Part 5 | ☐ |
| 1.6 | **Updates to the agent knowledge base** whenever a policy changes (fees, refund rules, timelines) | The AI checks the agent's facts against it | ☐ |
| 1.7 | A **list of words agents often mispronounce** (airline, hotel and place names, travel terms) | See Language Proficiency | ☐ |

Please put **full reasons in the "Areas Of Improvements" / "Comments" columns**, especially when a score is Average or Bad.
That reason is what the AI learns from.

---

## Part 2: The 6 sample calls (please explain these scores)

Some of your scores on the 6 sample calls had no remark, so we guessed the reason. Please tell us **why**
each of these was given. You can find the calls by recording ID.

| Recording | Agent | Score we need the reason for | Our guess | Answer: the real reason |
|---|---|---|---|---|
| 613425 | Amena Khatun Jumur | Solution Explanation = Average | Same issue as the remark: no approximate infant fare | |
| 613425 | Amena Khatun Jumur | First Contact Resolution = Average | Same: customer left without the infant fare | |
| 612923 | Amena Khatun Jumur | Solution Explanation = Average | Unknown | |
| 612923 | Amena Khatun Jumur | Language Proficiency = Bad | Pronunciation (Assalamualaikum, package, "jerom") + lethargic voice. Would **only one** of these also be Bad? | |
| 613606 | Imran Hossan | No Assistance = Average | Hold(s) during the call | |
| 613606 | Imran Hossan | Politeness and Empathy = Average | Gave an excuse for the hold ("network problem") / no empathy about the cancellation | |
| 613606 | Imran Hossan | Escalation = Average | Should have checked with the team because the refund amount was missing, instead of answering alone | |
| 613606 | Imran Hossan | First Contact Resolution = Bad | Wrong refund process explained, so the customer will need to call again | |
| 612865 | Imran Hossan | Language Proficiency = Bad | "ear astra" and "transfer". Is **two** mispronounced words the line for Bad? | |
| 613558 | Mahbub Rahman Meran | Product/Service Knowledge = Average | Unknown | |
| 613558 | Mahbub Rahman Meran | Solution Explanation = Average | Unknown | |
| 613558 | Mahbub Rahman Meran | First Contact Resolution = Average | Hotel issue still pending with the team | |
| 613558 | Mahbub Rahman Meran | No Assistance = Average | The long hold (about 1.5 minutes). How long is "long"? | |

---

## Part 3: General scoring rules

**3.1 How strict is "Good"?**
Our current rule: *Good means there is genuinely nothing to coach on that criterion. If the QA can point to
one concrete fault, it is Average.*
☐ Correct ☐ Change to: **Answer:**

**3.2 Criteria that don't come up in the call** (e.g. no escalation was needed).
Our current rule: *There is no N/A; a criterion that did not come up is scored Good.*
☐ Correct ☐ Change to: **Answer:**

**3.3 One mistake, several criteria.** In call 613606 one wrong refund explanation lowered Solution Explanation,
First Contact Resolution and Escalation. Is it normal for **one mistake to lower several criteria**? Which criteria
usually go down together? **Answer:**

**3.4 Average vs Bad.** In general, what turns an Average into a Bad: how serious the mistake is, the number of
mistakes, or whether the customer was affected? **Answer:**

**3.5 Incomplete recordings.** If the recording starts in the middle of the call or is cut off, how do you score
the greeting/closing and the rest? **Answer:**

**3.6 Inbound vs outbound.** Do any criteria work differently for **outbound** calls (e.g. tour follow-up
calls)? **Answer:**

**3.7 Calls in English or other languages.** Are some calls fully in English? Are they scored the same way? **Answer:**

**3.8 Overall rating bands.** Do you use bands on the total score (e.g. 9-10 Excellent, below 6 needs
coaching)? Is there a pass mark? **Answer:**

**3.9 Critical / fatal errors.** Is there any mistake that fails the **whole call** regardless of the other
scores (e.g. sharing wrong refund info, rude behaviour, data privacy breach)? **Answer:**

**3.10 Customer behaviour.** If the customer is rude, confused or keeps interrupting, do you score the agent
more leniently? **Answer:**

---

## Part 4: Call types

We have seen only 5 call types in your sheet. We made up the rest of the list. Please correct it, and add or
remove types until it matches **exactly** what QA writes in the "Call Type" column.

| Call type | Source | Keep? / Correct name | Short description (when to use it) |
|---|---|---|---|
| Child/Infant Add | your sheet | | |
| Cancelation Follow-Up | your sheet | | |
| After Booking Confirmation Complain | your sheet | | |
| Tour Details | your sheet | | |
| Tour Outbound Call | your sheet | | |
| New Booking Enquiry | **our guess** | | |
| Date Change | **our guess** | | |
| Refund Follow-Up | **our guess** | | |
| Payment Issue | **our guess** | | |
| Ticket/Voucher Not Received | **our guess** | | |
| Hotel Booking | **our guess** | | |
| Visa Enquiry | **our guess** | | |
| Other | **our guess** | | |
| *(add more)* | | | |

**4.1** Does the call type change how any criterion is scored? (e.g. on complaints, is empathy expected more
strongly?) **Answer:**

---

## Part 5: Scripts, holds and escalation

**5.1 Inbound greeting.** We wrote this from what agents said on the sample calls, not from an official script:

> Opening: "আসসালামু আলাইকুম, গোজায়ান থেকে \<agent name\> বলছি, কীভাবে সহযোগিতা করতে পারি?"
> Before closing: "আর কোনো তথ্য দিয়ে সহযোগিতা করতে পারি?"
> Closing: "আশা করছি আপনাকে কাঙ্ক্ষিত তথ্য/সার্ভিসটি প্রদান করতে পেরেছি ... কথা হচ্ছিল \<agent name\> এর সাথে, গোজায়ান থেকে, ভালো থাকবেন।"

☐ Correct ☐ The official script is: **Answer:**

**5.2 Outbound greeting.** We don't have this at all. What is the outbound opening and closing script? **Answer:**

**5.3** Which parts of the script are **mandatory** (e.g. salutation, agent name, "GoZayaan", "anything else?",
closing line)? Which missing part makes it Average, and which makes it Bad? **Answer:**

**5.4 IVR rating transfer.** We assume transferring the customer to the IVR at the end to rate the service is
normal and not a fault. ☐ Correct ☐ Change to: **Answer:**

**5.5 Hold procedure.** What is the correct hold procedure (ask permission, say how long, thank after)?
What is the **maximum hold time**, and how often must the agent check back? **Answer:**

**5.6 Booking ID first.** We assume agents must ask for the booking ID and check the booking in the system before
answering. ☐ Correct ☐ Change to: **Answer:**

**5.7 Escalation matrix.** Please fill in:

| Situation | Escalate to (team) | How (ticket, email, transfer) | Customer must be told / updated within |
|---|---|---|---|
| Refund amount missing from the quotation | | | |
| Hotel refuses booking / guest problem at the hotel | | | |
| Airline schedule change / flight problem | | | |
| Payment deducted but booking not confirmed | | | |
| Customer complaint | | | |
| Customer asks for a supervisor | | | |
| *(add more)* | | | |

**5.8** What must the agent **tell the customer** when escalating (ticket number, team name, timeline)? **Answer:**

---

## Part 6: Each criterion

For each criterion: our current definition of Good / Average / Bad (**written by us, not by GoZayaan**)
and our specific questions. Please correct the definitions directly if they are wrong.

### 6.1 Greeting Opening/Ending
*Your sheet: "Did the agent greet the customer using the company's standard greeting?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Opening with salutation and GoZayaan, and a polite closing. Small omissions (own name, "anything else?") are still Good | |
| Average | Opening or closing clearly rushed, or missing most of the standard script | |
| Bad | Opening or closing missing altogether, or the agent ended the call abruptly | |

- All 6 sample calls got Good here, so we have never seen your Average or Bad. **Please give an example of each.** **Answer:**
- Is a missing agent name or a missing "anything else?" question really still Good? **Answer:**

### 6.2 Active Listening
*Your sheet: "Did the agent listen attentively, understand customer needs, and ask relevant questions for clarification?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Understood the need first time, no repeated questions, every concern addressed | |
| Average | One lapse: one interruption, one avoidable clarification, or one concern only partly addressed | |
| Bad | Asked again for information the customer had already clearly given, misunderstood the need, or ignored a concern | |

- In 613558 the agent asked again for information the customer had given, and got **Bad**. Is asking again
  **once** always Bad, or only when it happens more than once? **Answer:**
- Is interrupting / talking over the customer judged here? How many interruptions make it Average or Bad? **Answer:**

### 6.3 Product/Service Knowledge
*Your sheet: "Did the agent have proper understanding of the product and knowledge?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Accurate and confident; facts checked before stating them; the customer got the information they asked for | |
| Average | Correct overall but incomplete: could have checked and given an answer/estimate and did not, or hesitant on routine points | |
| Bad | Stated wrong information, stated something as fact without checking it, or could not answer routine questions | |

- From the sample: *stating something without checking* (Sea Pearl vs Ramada, 612923) = **Bad**; *not checking
  something the customer asked for* (approximate infant fare, 613425) = **Average**. Is this the right line? **Answer:**
- Is **wrong information** always Bad, even if it is small (e.g. a timeline that is slightly off)? **Answer:**
- If the knowledge base does not cover the topic, how do you judge the agent's answer? **Answer:**

### 6.4 Solution Explanation
*Your sheet: "Did the agent clearly explain the solution to the customer?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | The customer clearly knows what will happen, when, how much, and what to do, and it matches the GoZayaan process | |
| Average | Explained, but missing a specific (amount, estimate, timeline or next step) or not fully clear | |
| Bad | Explained the wrong process, promised something the process does not support, or left the customer not knowing what happens next | |

- How is this different from Product/Service Knowledge? When a fact is wrong, which one goes down, or both? **Answer:**
- Must the agent always give a **timeline** (e.g. "refund in 1-5 working days")? **Answer:**

### 6.5 No Assistance
*Your sheet: "Did the agent handle the call independently without requiring additional assistance?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Handled the call independently; holds (if any) were short and productive | |
| Average | Long or repeated hold(s) without a productive outcome, or one consultation on a non-routine matter | |
| Bad | Needed help on routine matters, consulted more than once, or handed the call over because they could not handle it | |

- We assumed a hold of **about 1.5 minutes or more** with no clear answer = Average. What is the real limit? **Answer:**
- A hold to search flights/hotels that ends with a clear answer: is that fine (Good)? **Answer:**
- Is asking a colleague or supervisor **always** a fault, or only for routine questions? **Answer:**

### 6.6 Politeness and Empathy
*Your sheet's question for this column is the same as Escalation's ("Did the agent follow proper procedures for
escalating the issue if needed?"). It looks like a copy-paste mistake.*

- **What is the correct question for Politeness and Empathy?** **Answer:**

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Respectful and warm throughout; empathy shown where the situation called for it | |
| Average | Polite, but empathy missing where needed, poor hold etiquette, or flat / mechanical | |
| Bad | Rude, irritated, dismissive, argumentative, or blamed the customer | |

- We assumed *excuses for a hold (e.g. "network problem")* and *no empathy for a stressful situation* (missed flight,
  cancellation) = Average. Correct? **Answer:**
- Which words/phrases are expected (স্যার / ম্যাডাম, আপনি, specific empathy lines)? Which are not allowed? **Answer:**

### 6.7 Language Proficiency
*Your sheet: "Did the agent demonstrate clear pronunciation and maintain a consistent accent?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Clear, energetic, correctly pronounced speech for the whole call | |
| Average | **One** minor pronunciation slip, or a noticeable habitual filler phrase | |
| Bad | **Two or more** mispronounced words, or a clearly mispronounced common word, or a lethargic / low-energy voice | |

- The "one word = Average, two or more = Bad" line is **our guess** from 2 calls. What is the real rule? **Answer:**
- Is a **lethargic voice alone** (no pronunciation mistakes) Bad or Average? **Answer:**
- Words QA has marked so far: *Assalamualaikum, package ("pakej"), Air Astra ("ear astra"), transfer, "jerom"*.
  What is "jerom" (which word was mispronounced)? Please add more words agents commonly get wrong, with the correct way to say them. **Answer:**
- Mixing Bangla and English in a sentence: we assume this is **not** a fault, only mispronouncing the English word is. Correct? **Answer:**
- Filler phrases (e.g. saying "চেক করছি" while still talking, call 613320 = Average): which other habits count? **Answer:**

### 6.8 First Contact Resolution
*Your sheet: "Did the agent resolve the customer's issue during the first interaction?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Resolved, or fully actioned with only third-party processing left and clearly explained | |
| Average | Partly resolved: something the agent could have given (estimate, check, detail) was left open, or the outcome is still pending | |
| Bad | Not resolved, or resolved with a wrong process so the customer will have to call again | |

- If the issue **must** go to another team or the airline (outside the agent's control) and the agent did everything correctly, is that Good or Average? **Answer:**
- For outbound calls (e.g. tour follow-up), what counts as "resolved"? **Answer:**

### 6.9 Escalation
*Your sheet: "Did the agent follow proper procedures for escalating the issue if needed?"*

| Score | Our current definition | ✅ or correction |
|---|---|---|
| Good | Escalation not needed, OR needed and done by the procedure | |
| Average | Escalated (or should have checked with the team), but the handling or explanation was incomplete | |
| Bad | A needed escalation was not done, or a supervisor request was refused | |

- What is the difference between Average and Bad here? (In 613606 the agent should have checked with the team and got Average, not Bad.) **Answer:**
- Is escalating something the agent should have handled themselves a fault? Under which criterion? **Answer:**

### 6.10 QA Satisfaction
*Your sheet: "Was the QA examiner satisfied with the call?"*

On all 6 sample calls your score matched this pattern exactly, so the AI currently **calculates** it instead of judging it:

| Total of the other 9 criteria | QA Satisfaction |
|---|---|
| All 9 Good (9.0) | Good |
| 7.5 or more | Average |
| Below 7.5 | Bad |

- **Is this how you score it, or is it your overall judgement of the call?** **Answer:**
- None of the sample calls had all 9 Good, so we've never seen Good. Is "all 9 Good" the only way to get Good? **Answer:**
- In the sample, 7.5 gave Average and 6.5 gave Bad. What happens at **7.0**? **Answer:**
- Can one serious mistake (e.g. wrong refund process) make this Bad even when the other scores are high? **Answer:**

---

## Part 7: Practice scenarios (quick calibration)

Please score each scenario for the criteria listed, with a few words of reason. This shows us exactly where
your lines between Good, Average and Bad are.

| # | Scenario | Criterion | Your score (1 / 0.5 / 0) and reason |
|---|---|---|---|
| S1 | Agent forgets to say their name at the opening; everything else in the script is said | Greeting | |
| S2 | Agent ends the call without asking "anything else?" and without the closing line | Greeting | |
| S3 | Customer gave the booking ID at the start; 2 minutes later the agent asks for it again | Active Listening | |
| S4 | Agent puts the customer on hold for 2 minutes to check a fare, then gives the correct fare | No Assistance | |
| S5 | Agent puts the customer on hold twice (1 min each) and comes back saying "the team will let you know" | No Assistance | |
| S6 | Agent tells the customer the refund takes 7 days; the knowledge base says 1-5 working days | Product/Service Knowledge | |
| S7 | Customer asks about the date change charge; agent says "I can't say now, the team will email you" without checking | Product/Service Knowledge | |
| S8 | Agent explains the process correctly but does not mention the timeline | Solution Explanation | |
| S9 | Customer is upset about a missed flight; agent is polite but gives no empathy statement | Politeness and Empathy | |
| S10 | Agent mispronounces one airline name once; the rest of the call is clear and energetic | Language Proficiency | |
| S11 | Agent pronounces everything correctly but sounds tired and slow for the whole call | Language Proficiency | |
| S12 | The refund is with the airline; agent explains correctly and gives the timeline | First Contact Resolution | |
| S13 | Customer asks for a supervisor; agent says the supervisor is busy and continues the call | Escalation | |
| S14 | Agent escalates correctly but doesn't tell the customer when they will hear back | Escalation | |

---

## Part 8: Ongoing feedback (after go-live)

Once the AI is in use, QA evaluators can correct any AI score from the software. Please confirm:

**8.1** Who will review AI-scored calls, and roughly how many calls per week? **Answer:**

**8.2** The AI flags some calls as **"needs review"** when it is unsure. Will QA check those first? **Answer:**

**8.3** When QA changes an AI score, please always add a **one-line reason** ("why the AI was wrong"). These
reasons are what we turn into new rules. ☐ Agreed

**8.4** Who on your side can make the final call when a rule is unclear (the QA lead)? Name and contact:
**Answer:**

**8.5** Can we hold a short **calibration meeting** every 2 weeks for the first 2 months, to go through the calls
where the AI and QA disagreed? ☐ Yes ☐ No **Answer:**

---

*Thank you! Please send the filled-in document back together with the material in Part 1.*
