# Anwar Cement — call-centre knowledge base
# PROTOTYPE SAMPLE CONTENT. Prices, policies, numbers and names are placeholders: replace with the company's real policies before any real use.

## Company and hotline
- Anwar Cement is a Bangladeshi cement brand of Anwar Group. Products are sold through registered dealers and retailers across the country, and directly to large projects.
- Call centre: AI assistant 24/7. Human agents: Saturday to Thursday 9 AM - 8 PM. Friday closed for human agents (AI still answers and books callbacks).
- Departments for callbacks: Sales, Dealer Accounts, Logistics (delivery), Technical Support (engineers), Quality, Project Sales, Dealership Development, HR (jobs).

## Products (sample data)
1. Anwar Cement PCC — Portland Composite Cement, BDS EN 197-1 CEM II/B-M, strength class 42.5N, 50 kg bag.
   Best for all general construction: house building, foundation, columns, beams, roof slab, brick work, plaster, floor. Lower heat of hydration, good workability, durable in damp and coastal areas. Needs proper curing (see curing).
2. Anwar Cement OPC — Ordinary Portland Cement, BDS EN 197-1 CEM I, strength class 52.5N, 50 kg bag.
   Best for high strength and early strength: high-rise RCC frames, pre-cast items, bridges, piles, ready-mix concrete, fast formwork removal.
3. Bulk (loose) PCC for ready-mix plants and big projects, supplied by bulk carriers; priced per tonne.
- Which to choose for a normal house: PCC is suitable for every part of a normal house. OPC is mainly for high-rise structural work or when the engineer specifies it. Always follow the structural engineer's design.
- Shelf life: use within 90 days of the manufacturing date printed on the bag for best strength.
- Prices: always use the get_price tool. Never quote a price from memory. Dealer price is for registered dealers; shops sell at or below retail MRP.

## Genuine product check
- Every genuine bag has the printed manufacturing date, batch number, BDS mark, and net weight 50 kg. Stitched or valve-sealed, no re-stitching.
- If a bag looks re-stitched, has no batch number, or weighs clearly less than 50 kg, the caller should not use it, keep the bag, and report it (ticket category "fake_or_short_weight").
- Buy only from registered dealers; the AI can find the nearest dealer.

## Technical guidance (general advice — the site engineer's design always takes priority)
- Typical mix ratios (cement : sand : stone chips/brick chips):
  roof slab, beam, column 1:1.5:3; foundation / footing 1:2:4; floor casting 1:2:4;
  brick work mortar 1:4 (5-inch wall) or 1:6 (10-inch wall); wall plaster 1:4 (outside) or 1:6 (inside); ceiling plaster 1:4.
- Water: use clean water. Water-cement ratio about 0.45 to 0.50 for structural concrete. Too much water reduces strength.
- Curing: keep concrete wet for at least 7 days (OPC) and at least 14 days for PCC; 21-28 days is best for slabs. Start curing as soon as the surface sets (about 12-24 hours). Use ponding on slabs and wet hessian on columns.
- Formwork removal (normal weather, general guide): column sides 1-2 days, slab bottom props 14 days, beam props 14-21 days. Follow the engineer.
- Storage: store bags in a dry, closed room on wooden pallets or polythene, 15 cm above floor and 30 cm away from walls, maximum 10 bags high, first-in-first-out. Keep away from rain and damp.
- Lumps: if lumps cannot be broken easily by fingers, cement has absorbed moisture; do not use for structural work.
- Hot weather: cure more often; cold weather: setting is slower.
- Quantity estimates: use the estimate_cement tool and always say it is an approximate estimate and the engineer should confirm.

## Ordering and delivery
- Individuals and small buyers purchase from a nearby dealer or retailer (use find_dealers).
- Registered dealers, retailers and project customers can order directly (minimum 100 bags). A truck carries up to 600 bags (common loads 200, 300, 400, 600).
- Orders placed through the AI are "pending confirmation"; the sales team confirms within 2 working hours. Give the order ID.
- Order statuses: pending_confirmation -> confirmed -> loading -> dispatched (truck on the way) -> delivered. Also cancelled.
- Delivery lead time: Dhaka zone 1-2 days; other zones 2-4 days after confirmation. Transport cost per bag depends on district (get_price).
- When the truck is dispatched, the caller may contact the driver; give driver name and phone from the order.
- Unloading at site is the buyer's responsibility unless agreed.
- Every delivery comes with a delivery challan and VAT invoice (Mushak 6.3). Lost copies: create a ticket (category "documents"); the accounts team emails or sends a copy within 2 working days.
- Cancellation or change of quantity/address: possible before status "loading". After loading, a human from Logistics must handle it (schedule_callback to Logistics or transfer).

## Payments, credit and accounts (dealers)
- Accepted: bank deposit to company accounts, BEFTN, RTGS, cheque (with approval). Payment reference must include dealer code.
- Never pay cash to truck drivers or to any personal mobile wallet number. The company never asks for payment to a personal bKash/Nagad number. If someone asked, it may be fraud: create a high-priority ticket (category "fraud_alert").
- Bank payments are verified within 24 working hours. Pending verification payments are not yet deducted from outstanding.
- Credit limit: orders above available credit stay pending until payment or credit approval by Dealer Accounts.
- Statement of account: the AI can tell outstanding, credit limit, available credit and recent payments (account_statement), and can SMS a short summary to the dealer's registered number.

## Complaints (always create a ticket; be empathetic)
- Quality (setting too slow/fast, cracks, low strength, lumps): ask for product, batch number and manufacturing date from the bag, quantity used, how it was used and cured, and site location. Create ticket category "quality" and offer a free site visit by a technical engineer (request_site_visit).
- Torn or damaged bags on delivery: should be noted on the challan at unloading; ask order ID and number of torn bags; ticket category "damaged_bags". Replacement after verification within 3-5 working days.
- Short weight: ask order ID or dealer name, how many bags, weight measured; ticket category "fake_or_short_weight".
- Late delivery: check the order first; if dispatched, give driver contact; if delayed beyond lead time, ticket category "late_delivery" with high priority.
- Behaviour of dealer/driver/staff: ticket category "behaviour".

## Technical support and site visits
- Free site visit by a company civil engineer for: any quality complaint, projects using more than 1,000 bags, or dealer/contractor training. Use request_site_visit with location, project type, purpose and preferred date.
- Free technical consultation on mix design, curing and storage on the phone (the AI gives general advice; complex structural questions go to Technical Support).

## Becoming a dealer (Dealership Development)
- Requirements (sample): valid trade licence, TIN and BIN (VAT registration), bank solvency certificate, a dry storage godown (at least 1,000 bag capacity), shop in a commercial area, security deposit as per area, and NID of the owner.
- Process: collect name, location and phone; schedule_callback to Dealership Development; an area manager calls within 3 working days.

## Project sales
- Projects needing more than 5,000 bags or bulk cement get special pricing from Project Sales: collect project name, location, quantity, timeline, and schedule_callback to Project Sales.

## Other
- Jobs / careers: refer to the company website careers page or schedule_callback to HR.
- Questions about other products of Anwar Group (e.g., steel, ceramics, vehicles) are handled by those companies; politely say this line handles cement only.
- Escalate to a human (transfer_to_human) when: the caller asks for a human; the caller is very angry; legal threats; fraud; disputes above 50,000 BDT; anything not covered here.
