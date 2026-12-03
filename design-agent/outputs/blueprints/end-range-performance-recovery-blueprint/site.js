function showPage(id, updateHistory){
  if(typeof updateHistory==='undefined') updateHistory=true;
  document.querySelectorAll('.page').forEach(p=>p.classList.remove('active'));
  const el=document.getElementById('page-'+id);
  if(el){el.classList.add('active');window.scrollTo({top:0,behavior:'instant'});}
  document.querySelectorAll('.nlinks a,.nlinks span').forEach(a=>a.classList.remove('act'));
  const nav=document.getElementById('nav-'+id);
  if(nav)nav.classList.add('act');
  if(updateHistory){
    const target=(id==='home')?(location.pathname+location.search):('#'+id);
    if(('#'+id)!==location.hash || id==='home'){
      history.pushState({page:id},'',target);
    }
  }
  setTimeout(revealAll,80);
}
function sTo(id){
  setTimeout(()=>{
    const el=document.getElementById(id);
    if(el)el.scrollIntoView({behavior:'smooth',block:'start'});
  },150);
}
function toggleAcc(hdr){
  const item=hdr.parentElement;
  const wasOpen=item.classList.contains('open');
  item.closest('.acc').querySelectorAll('.acci').forEach(i=>i.classList.remove('open'));
  if(!wasOpen)item.classList.add('open');
}
function toggleMob(){document.getElementById('mobNav').classList.toggle('open');}
function switchTab(btn,idx){
  const wrap=btn.closest('.svtabs');
  wrap.querySelectorAll('.svtabbtn').forEach(b=>b.classList.remove('act'));
  wrap.querySelectorAll('.svpanel').forEach(p=>p.classList.remove('act'));
  btn.classList.add('act');
  wrap.querySelector('#svpanel-'+idx).classList.add('act');
}
function revealAll(){
  const obs=new IntersectionObserver(entries=>{
    entries.forEach(e=>{if(e.isIntersecting)e.target.classList.add('vis');});
  },{threshold:0.07});
  document.querySelectorAll('.rv:not(.vis)').forEach(el=>obs.observe(el));
}
window.addEventListener('scroll',()=>{
  document.querySelector('nav').style.boxShadow=window.scrollY>20?'0 4px 24px rgba(0,0,0,.4)':'none';
});
revealAll();

/* =========================================================
   CLIENT REVIEWS CAROUSEL
   To add/replace reviews: edit the REVIEWS array below.
   Each entry: { name, rating (1-5), text, tag (optional) }
   - Keep names to "First L." per privacy note unless the
     client has given permission to use their full name.
   - "tag" is an optional treatment/client category label;
     leave it out (or set to null) if none applies.
========================================================= */
const REVIEWS = [
  {
    name: "James G.",
    rating: 5,
    tag: "Nerve Pain",
    text: "Dr. Meeks has been a life saver. I came to her with a pinched nerve. She has been very attentive and easy to communicate with. Appreciate the time and effort she puts in reading reports from my other doctors... Each week I feel better than the last."
  },
  {
    name: "Mike C.",
    rating: 5,
    tag: "Athlete",
    text: "Finding Lindsey has been a blessing! Being a national champion powerlifter, I push my body to its limit often. Lindsey always goes out of her way to help me work through my setbacks so I can keep training, no matter how small the issue is... Her knowledge of the body and the sport has helped me extend my powerlifting career."
  },
  {
    name: "Daniel E.",
    rating: 5,
    tag: "Dry Needling",
    text: "I've had a great experience with Dr. Lindsey. She is a truly skilled and compassionate physical therapist. After struggling with forearm pain and limited mobility, I booked a consultation and she recommended I try dry needling, and I'm so glad I did... Almost immediately my pain decreased significantly and within a few days my range of motion improved, and I was able to return to doing pull ups. I highly recommend her to anyone seeking effective and personalized care."
  },
  {
    name: "Sadhu J.",
    rating: 5,
    tag: "Neck Pain",
    text: "I've had a couple of sessions with Dr. Lindsey. I booked the sessions due to having neck issues from MMA practice. I started feeling relief and less pain after my first session to the point where I felt I had full range of motion in my neck. After a couple more sessions I felt back at 100% with no pain. I would definitely recommend End Range Performance & Recovery."
  },
  {
    name: "Alan A.",
    rating: 5,
    tag: "Complex Recovery",
    text: "I've worked with many outpatient and home health physical therapists in recent years to slow down creeping paralysis stemming from spinal cancer. Due to her considerable medical knowledge and professional competence, I am today able to walk short distances rollator-assisted versus 100% wheelchair dependency, and that is huge... I am enormously grateful for Dr. Meeks' immense efforts and her inexhaustible patience with me."
  },
  {
    name: "Leslie P.",
    rating: 5,
    tag: "Wellness",
    text: "I can't recommend Dr. Lindsey Meeks highly enough! She's such an important part of my overall wellness routine. Her expertise, attentiveness, and genuine caring approach make her an amazing physical therapist... I have had great results, more mobility, and improved workouts since working with Dr. Lindsey. She's one of the best decisions I've made for my health."
  },
  {
    name: "Gregory R.",
    rating: 5,
    tag: "Return to Sport",
    text: "I met Lindsey through my golf coach, who noticed some limitations in my flexibility affecting my game. I'm a middle-aged man with limited mobility and a bad shoulder awaiting replacement. After just one session using her techniques \u2014 needling and other manipulation \u2014 I felt so much better and have already delayed my surgery... This is not your standard physical therapist. Well worth every penny. If you want to turn back the clock, Lindsey is your way."
  },
  {
    name: "Aida S.",
    rating: 5,
    tag: "Recovery",
    text: "I cannot recommend Lindsey enough! She is extremely knowledgeable, patient, and genuinely cares about all of her patients. I have a pretty rare condition she hadn't seen before, and she did a ton of research and reached out to colleagues to come up with the best treatment plan possible for me... I used to not be able to walk for long periods of time or even drive without immense pain, and I am doing both of those activities and more now!"
  }
];

function initReviewsCarousel(){
  const track=document.getElementById('revTrack');
  const dotsWrap=document.getElementById('revDots');
  const prevBtn=document.getElementById('revPrev');
  const nextBtn=document.getElementById('revNext');
  if(!track||!REVIEWS.length) return;

  track.innerHTML=REVIEWS.map((r,i)=>{
    const filled=Math.max(0,Math.min(5,r.rating));
    const stars='\u2605'.repeat(filled)+'\u2606'.repeat(5-filled);
    const tag=r.tag?`<span class="revtag">${r.tag}</span>`:'';
    return `<div class="revcard" role="group" aria-roledescription="slide" aria-label="Review ${i+1} of ${REVIEWS.length}">
      <div class="revstars" aria-hidden="true">${stars}</div>
      <p class="revtext">&#8220;${r.text}&#8221;</p>
      <div class="revfoot">
        <div>
          <div class="revauth">${r.name}</div>
          <div class="revsrc">&#11088; Google Review</div>
        </div>
        ${tag}
      </div>
    </div>`;
  }).join('');

  function cardsPerView(){
    const w=window.innerWidth;
    if(w>=1024) return 3;
    if(w>=640) return 2;
    return 1;
  }

  // moves one card at a time; maxIndex keeps the last view from overshooting
  function maxIndex(){
    return Math.max(0,REVIEWS.length-cardsPerView());
  }

  function cardStep(){
    const card=track.children[0];
    if(!card) return track.clientWidth;
    const gap=parseFloat(getComputedStyle(track).columnGap||getComputedStyle(track).gap)||18;
    return card.getBoundingClientRect().width+gap;
  }

  function buildDots(){
    const mi=maxIndex();
    dotsWrap.innerHTML='';
    for(let i=0;i<=mi;i++){
      const b=document.createElement('button');
      b.className='revdot'+(i===0?' act':'');
      b.setAttribute('aria-label','Go to review '+(i+1));
      b.addEventListener('click',()=>goToIndex(i));
      dotsWrap.appendChild(b);
    }
  }

  function currentIndex(){
    const step=cardStep();
    if(!step) return 0;
    return Math.round(track.scrollLeft/step);
  }

  function updateDots(){
    const dots=dotsWrap.querySelectorAll('.revdot');
    const idx=Math.min(currentIndex(),dots.length-1);
    dots.forEach((d,i)=>d.classList.toggle('act',i===idx));
  }

  // slow, gentle eased scroll instead of the browser's fast default smooth-scroll
  let scrollAnim=null;
  function animateTrackTo(targetLeft,duration){
    if(scrollAnim) cancelAnimationFrame(scrollAnim);
    const startLeft=track.scrollLeft;
    const change=targetLeft-startLeft;
    const startTime=performance.now();
    function step(now){
      const elapsed=now-startTime;
      const t=Math.min(1,elapsed/duration);
      const eased=t<0.5?2*t*t:1-Math.pow(-2*t+2,2)/2; // easeInOutQuad
      track.scrollLeft=startLeft+change*eased;
      if(t<1){ scrollAnim=requestAnimationFrame(step); } else { scrollAnim=null; }
    }
    scrollAnim=requestAnimationFrame(step);
  }

  function goToIndex(i){
    const mi=maxIndex();
    const target=Math.max(0,Math.min(mi,i));
    animateTrackTo(target*cardStep(),900);
  }

  function next(){
    const mi=maxIndex();
    const idx=currentIndex();
    goToIndex(idx>=mi?0:idx+1);
  }
  function prev(){
    const mi=maxIndex();
    const idx=currentIndex();
    goToIndex(idx<=0?mi:idx-1);
  }

  prevBtn.addEventListener('click',prev);
  nextBtn.addEventListener('click',next);

  track.addEventListener('keydown',(e)=>{
    if(e.key==='ArrowRight'){e.preventDefault();next();}
    if(e.key==='ArrowLeft'){e.preventDefault();prev();}
  });

  let scrollTimer=null;
  track.addEventListener('scroll',()=>{
    if(scrollTimer) clearTimeout(scrollTimer);
    scrollTimer=setTimeout(updateDots,80);
  });

  window.addEventListener('resize',()=>{
    buildDots();
    updateDots();
  });

  // slower autoplay, one card per step, pauses on hover/focus/touch interaction
  let autoplay=null;
  let paused=false;
  function startAutoplay(){
    if(autoplay) clearInterval(autoplay);
    autoplay=setInterval(()=>{ if(!paused) next(); },9000);
  }
  ['mouseenter','focusin','touchstart','pointerdown'].forEach(evt=>{
    track.parentElement.parentElement.addEventListener(evt,()=>{paused=true;},{passive:true});
  });
  ['mouseleave','focusout','touchend','pointerup'].forEach(evt=>{
    track.parentElement.parentElement.addEventListener(evt,()=>{paused=false;},{passive:true});
  });

  buildDots();
  startAutoplay();
}
initReviewsCarousel();

/* ===== HASH-BASED DEEP LINKING (for links coming from /articles/ pages,
   direct URLs like index.html#services, and browser back/forward) ===== */
function routeFromHash(){
  const map = {home:'home', services:'services', about:'about', faq:'faq', resources:'resources'};
  const h = (location.hash || '').replace('#','');
  if(map[h]){ showPage(map[h], false); }
}
window.addEventListener('DOMContentLoaded', routeFromHash);
window.addEventListener('hashchange', routeFromHash);
window.addEventListener('popstate', routeFromHash);

