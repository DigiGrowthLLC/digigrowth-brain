# Pinnacle pre-visit video: "What to expect at your visit"

Audience: a patient who has already booked and paid the $49 visit. Goal: they show up, relaxed, knowing what happens. Played from the confirmation text and the 24h reminder (`previsit_video.py`). Length ~60 to 75 seconds. One take, Brian to camera, in the clinic.

Rules applied (client-context.md): first person as Brian; positive voice, no competitors; "movement screen", never "TPI screen"; no $99 screen mention; no Medicare/age talk; no promise of a diagnosis or outcome. Texts and script avoid price talk beyond "you've already taken care of it".

**Items in [brackets] are unknown to me. Brian to confirm before filming.**

## Script

[VISUAL: Brian standing in the clinic lobby, smiling, handheld or tripod at chest height.]

Hi, I'm Brian. I'm the physical therapist you'll be seeing at Pinnacle.

Thanks for booking. I wanted to take a minute to tell you what your visit looks like, so there are no surprises.

[VISUAL: Exterior, then front door, 12511 Cantrell Road, Suite 100.]

You'll come to our clinic on Cantrell Road, Suite 100, in West Little Rock. [Parking / where to park / which door.] Please arrive about [10] minutes early.

[VISUAL: Brian in the treatment area.]

Wear something comfortable you can move in. [Shorts or athletic pants are great.] If golf is what's holding you back, bring your golf shoes or tell us about your swing.

[VISUAL: Brian sitting with a chair across from him, as if with a patient.]

We start by talking. I want to hear what hurts, when it started, and what you want to get back to doing.

[VISUAL: Brian demonstrating a simple movement, such as a hip hinge or reaching overhead.]

Then I look at how you move. It's a simple movement screen. Nothing painful, and you set the pace.

[VISUAL: Back to camera, relaxed.]

At the end I'll give you a straight answer: what I think is going on, and whether we're a good fit for each other. If we're not, I'll tell you that too.

[Brian: optional one line on what happens next if it's a fit, only if true.]

If anything changes, use the link in your text to move your visit. Otherwise, that's it.

[VISUAL: Brian smiling, small wave.]

I'm looking forward to meeting you.

## Last line
"I'm looking forward to meeting you."

## Shot list
- Brian to camera, lobby (intro and outro)
- Exterior and front door of Suite 100
- Brian at a table or chair, conversation setup
- Brian demonstrating one easy movement
- Optional: front desk (Madison) waving, if she's happy to be on camera

## Filming notes
- Vertical (9:16), phone is fine, natural light, good audio (lapel or phone close to him).
- Under 80 seconds. The page autoplays nothing; the patient taps play.
- Export mp4 (H.264). Upload goes through `POST /api/clients/5/previsit-video/presign` then `PUT /api/clients/5/previsit-video`.
