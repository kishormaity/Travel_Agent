# K03 offer matching and price validation

Match takes selection terms without any search ID. The candidate must supply a native provider identity, a positive availability assertion and a current observation interval. Missing required facts fail validation. Unknown, future, stale or estimated evidence yields UNVERIFIED. Exact serialized terms yield EXACT. Differences yield SEPARATE_OFFER and block the old selection. The booking port separately checks provider and native ID on lookup and refresh.

Ordered journey numbers and contiguous segments, airport codes, flight numbers, offset-aware local dates and times, class and baggage are material. Hotel terms include canonical property identity, city, country, integer microdegree coordinates, dates, category, meal plan, rooms, inventory and guests per room. Both require adult, child and infant counts, policies and full terms.

Whole-party totals must equal base plus taxes plus mandatory fees in integer minor units. No mixed-currency conversion or guessed omissions. Equal totals with a new fee split differ. Comparisons are deliberately conservative, including inventory counts. A real adapter still needs verified currency exponents, property mapping, traveler categories, per-room allocation, timezone rules, inventory coverage and a definition of complete policies. Free text is compared literally and never executed.
