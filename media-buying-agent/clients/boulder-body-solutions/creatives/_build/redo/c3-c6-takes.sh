#!/usr/bin/env bash
# C3 + C6 redo takes (approved by Dylan 2026-11-09, $4.80). Blocked: fal.ai balance exhausted. Re-run after top-up.
cd "C:/Users/dylan/Videos/Business/AI Agents/DigiGrowth-Brain/content-agent"
export SSL_CERT_FILE="C:/Users/dylan/AppData/Roaming/Python/Python314/site-packages/certifi/cacert.pem"
W="../media-buying-agent/clients/boulder-body-solutions/creatives/_build/redo"; mkdir -p "$W/takes"
take(){ doppler run --project digigrowth --config prd -- python tools/generate_creative.py video "Handheld front-camera selfie video, vertical 9:16, candid UGC, ordinary phone quality. $3 talks straight into the camera and says exactly: \"$5\" $4 No music, no subtitles, no on-screen text." --model veo31-fast --image "$W/$2" --duration 8 --out "$W/takes/$1.mp4" > "$W/takes/$1.log" 2>&1; echo "$1 exit $?"; }
V3="The man, early 40s, annoyed and a bit out of breath, plain conversational American voice,"; S3="Wind and gravel-lot ambience, a car door in the distance."
V6="The man, about 50, dry fed-up tone, plain conversational American voice,"; S6="Quiet garage ambience, slight echo."
take c3-t1 c3-a.png "$V3" "$S3" "A doctor told me, if it hurts, maybe you just can't run anymore. Nobody even checked my muscles." &
take c3-t2 c3-a.png "$V3" "$S3" "A DPT in Boulder tests which muscles quit, one by one. Before you hang up the shoes." &
take c6-t1 c6-b.png "$V6" "$S6" "My MRI says everything's normal. Bending over says otherwise. A scan can't show which muscles turn on." &
take c6-t2 c6-b.png "$V6" "$S6" "A DPT in Boulder tests exactly that, one muscle at a time. Forty-nine bucks. Ten spots a month." &
wait
# Then assemble with media-buying-agent/tools/assemble_ugc_ad.py using end_card "style": "simple" (Max review for C3, Amie for C6).
