// =============================================================================
// GoZayaan policies, scripts and processes (the AI's source of truth)
//
// Every .md file in this folder is sent to the AI with every call, so it
// can check whether what the agent said and did was CORRECT. Put GoZayaan's
// agent knowledge base here (you can split it into several .md files by topic,
// e.g. flights.md, hotels.md, tours.md, visa.md).
//
// RULES
// - Lines starting with // are comments and are NOT sent to the AI.
// - Only write real GoZayaan policy. Anything here is treated as the truth.
// - Short, factual bullets with exact numbers and timelines work best.
// =============================================================================

# Standard greeting and closing (as heard on GoZayaan calls)
- Inbound opening: "আসসালামু আলাইকুম, গোজায়ান থেকে <agent name> বলছি, কীভাবে সহযোগিতা করতে পারি?"
- Before closing: "আর কোনো তথ্য দিয়ে সহযোগিতা করতে পারি?"
- Closing: "আশা করছি আপনাকে কাঙ্ক্ষিত তথ্য/সার্ভিসটি প্রদান করতে পেরেছি ... কথা হচ্ছিল <agent name> এর সাথে, গোজায়ান থেকে, ভালো থাকবেন।"
- Agents may transfer the customer to the IVR to rate the service (out of 5) at the end of the call. This is normal and is not a transfer for help.
// Outbound opening script: <add>

# Booking IDs
- Flight bookings start with FB- (e.g. FB-MQ2611240751); hotel bookings start with HB- (e.g. HB-SL2611130088).
- Agents ask for the booking ID first and check the booking in the system before answering.

# Flight cancellation and refund (quotation process)
- When a customer requests cancellation / refund, GoZayaan's team shares a quotation by email that states the refundable amount.
- If the quotation does NOT yet state the refundable amount: the agent must tell the customer that once the customer confirms, the team will cross-check the details with the airline and share the refundable (tax) amount in a quotation. The ticket is cancelled only after the customer gives final confirmation on that quotation.
- The agent must NOT tell the customer that the refund will be initiated as soon as they reply, when the refund amount has not been shared yet.
- Once GoZayaan has refunded (after the customer's "I Agree" and the cancellation confirmation email), the refund reaches the original payment method within 3-5 working days (CE Scenario Guide).
- Biman Bangladesh Airlines: after a missed flight the airline suspends the booking for 2-3 working days; a cancel / reschedule request can be submitted to the airline only after the suspension is withdrawn.
- PTR (online Change / Cancel Booking request) can be used once per booking: for one-way flights until the flight time, for round-trip / multi-city until the departure segment. Otherwise the agent creates a ticket for the support team.
// - Date change / reissue charges: <airline penalty + fare difference + GoZayaan service charge>

# Infants and children (flights)
- Infants and children must be selected at booking; the fare breakdown shows the infant / child fare.
- If an infant was not added at booking, the agent should search the same flight to see the current infant fare and give the customer an approximate amount, rather than only saying "it cannot be said in advance".
- Infant add after booking: Bookings > Change Booking > write "Infant Add Request"; the team emails asking for documents (domestic: birth certificate / vaccination card; international: passport), then shares a quotation with the total extra amount; the customer replies "I Agree" with the payment method, pays and shares the screenshot; the team then emails the updated ticket.

# Hotels and tour packages
- Never state a hotel's price, availability or room type, or compare two hotels' prices, without checking it first.
// - Foreign-guest restrictions on local-rate hotel bookings: <process>
// - Package inclusions and payment schedule: <add>

# Escalation
// - Hotel refuses booking / guest issue -> <team>, customer to be updated within <time>
// - Refund amount missing from a quotation -> <team>
// - Complaint -> <team>, ticket number given to customer
