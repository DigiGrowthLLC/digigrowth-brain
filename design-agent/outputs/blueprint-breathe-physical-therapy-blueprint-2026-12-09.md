# Blueprint: Breathe Physical Therapy (Ross Craig), 2026-12-09

- URL: https://pages.digigrowthllc.com/lp/breathe-physical-therapy-blueprint
- Format: default growth blueprint, "Demo Offer" with placeholder prices ($XXX struck, $XX, 10 spots). Sent to prospect: no (live-test link only).
- Contact: Breathe Physical Therapy, LLC, id 94136c46-e965-41fb-975c-ac073835fcb4, (509) 392-2574.
- Own videos: none usable (Instagram has 1 reel). Row omitted by Dylan's call.
- AI ads: ugc-thursday (Jen K.), static_review (Jared R., new male-shoulder AI photo, cached in references/default-ads/photos), ugc-square-one (Mariana N.). Per-prospect takes th-t2, sq-t2 (Veo 3.1 Fast). Offer takes are the cached unpriced ones (`offer.placeholder: true` keeps the voice unpriced while the end card/static show $XX).
- Presentation placeholders: 5.0 stars on ads, end cards, funnel, booking page (Breathe has no Google reviews). Never use in real ads.
- Persona: every text/call is "Maddie, an assistant of Ross at Breathe PT". Live chat: lead form -> 30 s -> first text, then ~15 s per reply, qualifying questions, real Breathe hours (marker in chat_context). Voice demo: stock style, normal speed, "Maddie".
- Outcomes section shows the real portal outcome card (rendered from PatientOutcomeCard.jsx on example data); results section shows the two sample dashboards.
- Backend changes shipped with it: blueprint_chat.py (hours, qualifying note, persona), blueprint_voice.py, booking_page.py (price_label).
- Visit length removed from marketing copy; the booking preview still shows the event's duration_min (60).
- fal spend: about $5. Env note: FAL_KEY in Doppler was briefly a 1-character value after a bad paste (fixed, 72 chars); Railway's copy was not checked.
