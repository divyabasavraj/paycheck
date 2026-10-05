// PayCheck shift logger. The worker taps through each order while the phone logs where they are;
// the server (shift.py, gps.py) turns that into km and waiting minutes per order.
//
// Nothing here is sent anywhere before the consent screen is agreed to, and GPS runs only while
// a shift is on. Points and taps are queued in localStorage and sent in batches, so a rider in a
// basement or a lift loses nothing: the queue is sent when the signal comes back.
"use strict";

const PLATFORMS = ["swiggy", "zomato", "blinkit", "zepto", "instamart", "other"];
const NEXT = { accepted: "at_pickup", at_pickup: "picked_up", picked_up: "delivered" };
const SEND_EVERY_MS = 20000;
const KEEP_EVERY_MS = 5000;  // a fix at most this often unless the rider moved...
const KEEP_MOVED_M = 20;     // ...this far

// Fixed words, translated by hand like i18n.py. Keys missing in a language fall back to English.
const WORDS = {
  en: {
    shift: "Shift", consent_title: "Log your own trips",
    c_what_h: "What is recorded",
    c_what: "Your location, only while a shift is switched on here, plus the buttons you tap for each order and its number if you type it. Never in the background, never when the shift is off.",
    c_why_h: "Why", c_why: "To work out how far you rode and how long you waited for each order, and check that against what the app paid you.",
    c_who_h: "Who sees it",
    c_who: "Only you and PayCheck. It is never sent to Swiggy, Zomato or any other company, and never sold. If your trips are ever used together with other riders', it is only totals, without your name or your routes.",
    c_stop_h: "Stop any time", c_stop: "\"Stop sharing\" at the bottom of this page deletes every location and tap you have logged.",
    agree: "I agree", decline: "Not now",
    start_shift: "Start shift", end_shift: "End shift",
    keep_open: "Keep this page open on screen while you ride. Phones stop sharing location when the screen locks.",
    which_app: "Which app is this order from?", order_ref: "Order number (optional)",
    accepted: "Got an order", cancelled: "Order cancelled",
    to_restaurant: "Riding to the restaurant", at_restaurant: "Waiting at the restaurant", to_customer: "Riding to the customer",
    at_pickup: "Reached restaurant", picked_up: "Picked up", delivered: "Delivered",
    since: "since {time}", min: "{n} min",
    today: "Today", no_trips: "No trips yet.",
    to_restaurant_l: "to restaurant", to_customer_l: "to customer", waited_l: "waited",
    open_l: "in progress", cancelled_l: "cancelled", gaps: "GPS had gaps, so the real distance is probably longer.",
    withdraw: "Stop sharing and delete my trips",
    confirm_withdraw: "Delete every location and tap you have logged? This can't be undone.",
    start_again: "Open this link again whenever you want to start.",
    withdrawn: "Deleted. Nothing is being recorded.",
    declined: "OK. Nothing has been recorded. Open this link again whenever you want to start.",
    sync_ok: "All saved", sync_wait: "{n} waiting for signal",
    gps_denied: "Location is blocked for this page. Allow it in your browser's site settings, then tap Start shift again.",
    gps_weak: "Looking for GPS signal…", gps_none: "This browser can't share location. Try Chrome.",
    link_bad_t: "This link has stopped working", link_bad: "Send TRIPS to PayCheck on WhatsApp for a new link.",
    offline_t: "No connection", offline: "Open this link again when you have signal.",
  },
  hi: {
    shift: "शिफ़्ट", consent_title: "अपनी ट्रिप ख़ुद रिकॉर्ड करें",
    c_what_h: "क्या रिकॉर्ड होता है",
    c_what: "आपकी लोकेशन, सिर्फ़ तब जब यहाँ शिफ़्ट चालू हो, और हर ऑर्डर के लिए आपके दबाए बटन और ऑर्डर नंबर अगर आप लिखें। बैकग्राउंड में कभी नहीं, शिफ़्ट बंद होने पर कभी नहीं।",
    c_why_h: "क्यों", c_why: "यह पता करने के लिए कि हर ऑर्डर में आप कितना चले और कितना इंतज़ार किया, और इसे ऐप के दिए पैसे से मिलाने के लिए।",
    c_who_h: "कौन देख सकता है",
    c_who: "सिर्फ़ आप और PayCheck। यह Swiggy, Zomato या किसी और कंपनी को कभी नहीं भेजा जाता, और कभी बेचा नहीं जाता। अगर कभी आपकी ट्रिप दूसरे राइडरों के साथ जोड़ी जाएँ, तो सिर्फ़ कुल आँकड़े, बिना आपके नाम या रास्ते के।",
    c_stop_h: "कभी भी बंद करें", c_stop: "इस पेज के नीचे \"शेयर करना बंद करें\" दबाने से आपकी हर लोकेशन और हर बटन का रिकॉर्ड मिट जाता है।",
    agree: "मैं सहमत हूँ", decline: "अभी नहीं",
    start_shift: "शिफ़्ट शुरू करें", end_shift: "शिफ़्ट ख़त्म करें",
    keep_open: "राइड करते समय यह पेज स्क्रीन पर खुला रखें। स्क्रीन लॉक होते ही फ़ोन लोकेशन देना बंद कर देता है।",
    which_app: "यह ऑर्डर किस ऐप का है?", order_ref: "ऑर्डर नंबर (ज़रूरी नहीं)",
    accepted: "ऑर्डर मिला", cancelled: "ऑर्डर कैंसल हुआ",
    to_restaurant: "रेस्टोरेंट जा रहे हैं", at_restaurant: "रेस्टोरेंट पर इंतज़ार", to_customer: "कस्टमर के पास जा रहे हैं",
    at_pickup: "रेस्टोरेंट पहुँच गया", picked_up: "ऑर्डर उठा लिया", delivered: "डिलीवर कर दिया",
    since: "{time} से", min: "{n} मिनट",
    today: "आज", no_trips: "अभी कोई ट्रिप नहीं।",
    to_restaurant_l: "रेस्टोरेंट तक", to_customer_l: "कस्टमर तक", waited_l: "इंतज़ार",
    open_l: "चल रही है", cancelled_l: "कैंसल", gaps: "GPS बीच में रुका, असली दूरी शायद ज़्यादा है।",
    withdraw: "शेयर करना बंद करें और मेरी ट्रिप मिटाएँ",
    confirm_withdraw: "आपकी हर लोकेशन और हर बटन का रिकॉर्ड मिटा दें? यह वापस नहीं होगा।",
    start_again: "जब शुरू करना हो, यह लिंक फिर से खोलें।",
    withdrawn: "मिटा दिया। अब कुछ रिकॉर्ड नहीं हो रहा।",
    declined: "ठीक है। कुछ भी रिकॉर्ड नहीं हुआ। जब शुरू करना हो, यह लिंक फिर से खोलें।",
    sync_ok: "सब सेव हो गया", sync_wait: "{n} सिग्नल का इंतज़ार कर रहे हैं",
    gps_denied: "इस पेज के लिए लोकेशन बंद है। ब्राउज़र की साइट सेटिंग में इसे चालू करें, फिर \"शिफ़्ट शुरू करें\" दबाएँ।",
    gps_weak: "GPS सिग्नल ढूँढ रहे हैं…", gps_none: "यह ब्राउज़र लोकेशन नहीं दे सकता। Chrome में खोलें।",
    link_bad_t: "यह लिंक अब काम नहीं करता", link_bad: "नए लिंक के लिए WhatsApp पर PayCheck को TRIPS भेजें।",
    offline_t: "इंटरनेट नहीं है", offline: "सिग्नल आने पर यह लिंक फिर से खोलें।",
  },
  bn: {
    shift: "শিফট", consent_title: "নিজের ট্রিপ নিজেই রেকর্ড করুন",
    c_what_h: "কী রেকর্ড হয়",
    c_what: "আপনার লোকেশন, শুধু যখন এখানে শিফট চালু থাকে, আর প্রতিটা অর্ডারে আপনি যে বোতাম টেপেন আর অর্ডার নম্বর যদি লেখেন। ব্যাকগ্রাউন্ডে কখনো না, শিফট বন্ধ থাকলে কখনো না।",
    c_why_h: "কেন", c_why: "প্রতিটা অর্ডারে আপনি কত দূর গেলেন আর কতক্ষণ অপেক্ষা করলেন তা বের করতে, আর অ্যাপ যা টাকা দিয়েছে তার সঙ্গে মেলাতে।",
    c_who_h: "কে দেখতে পায়",
    c_who: "শুধু আপনি আর PayCheck। এটা Swiggy, Zomato বা অন্য কোনো কোম্পানিকে কখনো পাঠানো হয় না, কখনো বিক্রি হয় না। যদি কখনো অন্য রাইডারদের সঙ্গে মিলিয়ে দেখা হয়, তবে শুধু মোট হিসাব, আপনার নাম বা রাস্তা ছাড়া।",
    c_stop_h: "যখন খুশি বন্ধ করুন", c_stop: "এই পেজের নিচে \"শেয়ার বন্ধ করুন\" টিপলে আপনার সব লোকেশন আর বোতামের রেকর্ড মুছে যায়।",
    agree: "আমি রাজি", decline: "এখন না",
    start_shift: "শিফট শুরু করুন", end_shift: "শিফট শেষ করুন",
    keep_open: "চালানোর সময় এই পেজটা স্ক্রিনে খোলা রাখুন। স্ক্রিন লক হলে ফোন লোকেশন দেওয়া বন্ধ করে দেয়।",
    which_app: "এই অর্ডার কোন অ্যাপের?", order_ref: "অর্ডার নম্বর (দরকার নেই)",
    accepted: "অর্ডার পেয়েছি", cancelled: "অর্ডার বাতিল",
    to_restaurant: "রেস্টুরেন্টে যাচ্ছেন", at_restaurant: "রেস্টুরেন্টে অপেক্ষা", to_customer: "কাস্টমারের কাছে যাচ্ছেন",
    at_pickup: "রেস্টুরেন্টে পৌঁছেছি", picked_up: "অর্ডার নিয়েছি", delivered: "ডেলিভারি হয়ে গেছে",
    since: "{time} থেকে", min: "{n} মিনিট",
    today: "আজ", no_trips: "এখনো কোনো ট্রিপ নেই।",
    to_restaurant_l: "রেস্টুরেন্ট পর্যন্ত", to_customer_l: "কাস্টমার পর্যন্ত", waited_l: "অপেক্ষা",
    open_l: "চলছে", cancelled_l: "বাতিল", gaps: "GPS মাঝে থেমেছিল, আসল দূরত্ব সম্ভবত বেশি।",
    withdraw: "শেয়ার বন্ধ করুন আর আমার ট্রিপ মুছুন",
    confirm_withdraw: "আপনার সব লোকেশন আর বোতামের রেকর্ড মুছে দেব? এটা ফেরানো যাবে না।",
    start_again: "শুরু করতে চাইলে এই লিংক আবার খুলুন।",
    withdrawn: "মুছে দেওয়া হয়েছে। এখন কিছুই রেকর্ড হচ্ছে না।",
    declined: "ঠিক আছে। কিছুই রেকর্ড হয়নি। শুরু করতে চাইলে এই লিংক আবার খুলুন।",
    sync_ok: "সব সেভ হয়েছে", sync_wait: "{n}টি সিগন্যালের অপেক্ষায়",
    gps_denied: "এই পেজের জন্য লোকেশন বন্ধ। ব্রাউজারের সাইট সেটিংসে চালু করুন, তারপর \"শিফট শুরু করুন\" টিপুন।",
    gps_weak: "GPS সিগন্যাল খুঁজছি…", gps_none: "এই ব্রাউজার লোকেশন দিতে পারে না। Chrome-এ খুলুন।",
    link_bad_t: "এই লিংক আর কাজ করে না", link_bad: "নতুন লিংকের জন্য WhatsApp-এ PayCheck-কে TRIPS পাঠান।",
    offline_t: "ইন্টারনেট নেই", offline: "সিগন্যাল এলে এই লিংক আবার খুলুন।",
  },
  kn: {
    shift: "ಶಿಫ್ಟ್", consent_title: "ನಿಮ್ಮ ಟ್ರಿಪ್‌ಗಳನ್ನು ನೀವೇ ದಾಖಲಿಸಿ",
    c_what_h: "ಏನು ದಾಖಲಾಗುತ್ತದೆ",
    c_what: "ನಿಮ್ಮ ಲೊಕೇಶನ್, ಇಲ್ಲಿ ಶಿಫ್ಟ್ ಆನ್ ಇರುವಾಗ ಮಾತ್ರ, ಜೊತೆಗೆ ಪ್ರತಿ ಆರ್ಡರ್‌ಗೆ ನೀವು ಒತ್ತುವ ಬಟನ್‌ಗಳು ಮತ್ತು ನೀವು ಬರೆದರೆ ಆರ್ಡರ್ ನಂಬರ್. ಹಿನ್ನೆಲೆಯಲ್ಲಿ ಎಂದೂ ಇಲ್ಲ, ಶಿಫ್ಟ್ ಆಫ್ ಇದ್ದಾಗ ಎಂದೂ ಇಲ್ಲ.",
    c_why_h: "ಏಕೆ", c_why: "ಪ್ರತಿ ಆರ್ಡರ್‌ನಲ್ಲಿ ನೀವು ಎಷ್ಟು ದೂರ ಹೋದಿರಿ ಮತ್ತು ಎಷ್ಟು ಹೊತ್ತು ಕಾದಿರಿ ಎಂದು ಲೆಕ್ಕ ಹಾಕಲು, ಮತ್ತು ಆ್ಯಪ್ ಕೊಟ್ಟ ಹಣದ ಜೊತೆ ಹೋಲಿಸಲು.",
    c_who_h: "ಯಾರು ನೋಡಬಹುದು",
    c_who: "ನೀವು ಮತ್ತು PayCheck ಮಾತ್ರ. ಇದನ್ನು Swiggy, Zomato ಅಥವಾ ಬೇರೆ ಯಾವ ಕಂಪನಿಗೂ ಕಳುಹಿಸುವುದಿಲ್ಲ, ಮಾರುವುದಿಲ್ಲ. ಬೇರೆ ರೈಡರ್‌ಗಳ ಜೊತೆ ಸೇರಿಸಿ ನೋಡಿದರೆ, ಒಟ್ಟು ಲೆಕ್ಕ ಮಾತ್ರ, ನಿಮ್ಮ ಹೆಸರು ಅಥವಾ ದಾರಿ ಇಲ್ಲದೆ.",
    c_stop_h: "ಯಾವಾಗ ಬೇಕಾದರೂ ನಿಲ್ಲಿಸಿ", c_stop: "ಈ ಪುಟದ ಕೆಳಗೆ \"ಹಂಚಿಕೆ ನಿಲ್ಲಿಸಿ\" ಒತ್ತಿದರೆ ನಿಮ್ಮ ಎಲ್ಲಾ ಲೊಕೇಶನ್ ಮತ್ತು ಬಟನ್ ದಾಖಲೆಗಳು ಅಳಿಸಿಹೋಗುತ್ತವೆ.",
    agree: "ನಾನು ಒಪ್ಪುತ್ತೇನೆ", decline: "ಈಗ ಬೇಡ",
    start_shift: "ಶಿಫ್ಟ್ ಶುರು ಮಾಡಿ", end_shift: "ಶಿಫ್ಟ್ ಮುಗಿಸಿ",
    keep_open: "ರೈಡ್ ಮಾಡುವಾಗ ಈ ಪುಟವನ್ನು ಸ್ಕ್ರೀನ್‌ನಲ್ಲಿ ತೆರೆದಿಡಿ. ಸ್ಕ್ರೀನ್ ಲಾಕ್ ಆದರೆ ಫೋನ್ ಲೊಕೇಶನ್ ಕೊಡುವುದನ್ನು ನಿಲ್ಲಿಸುತ್ತದೆ.",
    which_app: "ಈ ಆರ್ಡರ್ ಯಾವ ಆ್ಯಪ್‌ನದು?", order_ref: "ಆರ್ಡರ್ ನಂಬರ್ (ಬೇಕಿಲ್ಲ)",
    accepted: "ಆರ್ಡರ್ ಸಿಕ್ಕಿತು", cancelled: "ಆರ್ಡರ್ ರದ್ದಾಯಿತು",
    to_restaurant: "ರೆಸ್ಟೋರೆಂಟ್‌ಗೆ ಹೋಗುತ್ತಿದ್ದೀರಿ", at_restaurant: "ರೆಸ್ಟೋರೆಂಟ್‌ನಲ್ಲಿ ಕಾಯುತ್ತಿದ್ದೀರಿ", to_customer: "ಗ್ರಾಹಕರ ಬಳಿ ಹೋಗುತ್ತಿದ್ದೀರಿ",
    at_pickup: "ರೆಸ್ಟೋರೆಂಟ್ ತಲುಪಿದೆ", picked_up: "ಆರ್ಡರ್ ತೆಗೆದುಕೊಂಡೆ", delivered: "ಡೆಲಿವರಿ ಆಯಿತು",
    since: "{time} ರಿಂದ", min: "{n} ನಿಮಿಷ",
    today: "ಇಂದು", no_trips: "ಇನ್ನೂ ಯಾವ ಟ್ರಿಪ್ ಇಲ್ಲ.",
    to_restaurant_l: "ರೆಸ್ಟೋರೆಂಟ್‌ವರೆಗೆ", to_customer_l: "ಗ್ರಾಹಕರವರೆಗೆ", waited_l: "ಕಾದದ್ದು",
    open_l: "ನಡೆಯುತ್ತಿದೆ", cancelled_l: "ರದ್ದು", gaps: "GPS ನಡುವೆ ನಿಂತಿತ್ತು, ನಿಜವಾದ ದೂರ ಬಹುಶಃ ಹೆಚ್ಚು.",
    withdraw: "ಹಂಚಿಕೆ ನಿಲ್ಲಿಸಿ ಮತ್ತು ನನ್ನ ಟ್ರಿಪ್‌ಗಳನ್ನು ಅಳಿಸಿ",
    confirm_withdraw: "ನಿಮ್ಮ ಎಲ್ಲಾ ಲೊಕೇಶನ್ ಮತ್ತು ಬಟನ್ ದಾಖಲೆಗಳನ್ನು ಅಳಿಸಲೇ? ಇದನ್ನು ಹಿಂಪಡೆಯಲಾಗದು.",
    start_again: "ಶುರು ಮಾಡಬೇಕೆಂದಾಗ ಈ ಲಿಂಕ್ ಮತ್ತೆ ತೆರೆಯಿರಿ.",
    withdrawn: "ಅಳಿಸಲಾಗಿದೆ. ಈಗ ಏನೂ ದಾಖಲಾಗುತ್ತಿಲ್ಲ.",
    declined: "ಸರಿ. ಏನೂ ದಾಖಲಾಗಿಲ್ಲ. ಶುರು ಮಾಡಬೇಕೆಂದಾಗ ಈ ಲಿಂಕ್ ಮತ್ತೆ ತೆರೆಯಿರಿ.",
    sync_ok: "ಎಲ್ಲಾ ಉಳಿಸಲಾಗಿದೆ", sync_wait: "{n} ಸಿಗ್ನಲ್‌ಗಾಗಿ ಕಾಯುತ್ತಿವೆ",
    gps_denied: "ಈ ಪುಟಕ್ಕೆ ಲೊಕೇಶನ್ ತಡೆಯಲಾಗಿದೆ. ಬ್ರೌಸರ್‌ನ ಸೈಟ್ ಸೆಟ್ಟಿಂಗ್‌ನಲ್ಲಿ ಅನುಮತಿಸಿ, ನಂತರ \"ಶಿಫ್ಟ್ ಶುರು ಮಾಡಿ\" ಒತ್ತಿ.",
    gps_weak: "GPS ಸಿಗ್ನಲ್ ಹುಡುಕುತ್ತಿದೆ…", gps_none: "ಈ ಬ್ರೌಸರ್ ಲೊಕೇಶನ್ ಕೊಡಲಾರದು. Chrome ನಲ್ಲಿ ತೆರೆಯಿರಿ.",
    link_bad_t: "ಈ ಲಿಂಕ್ ಈಗ ಕೆಲಸ ಮಾಡುವುದಿಲ್ಲ", link_bad: "ಹೊಸ ಲಿಂಕ್‌ಗಾಗಿ WhatsApp ನಲ್ಲಿ PayCheck ಗೆ TRIPS ಕಳುಹಿಸಿ.",
    offline_t: "ಇಂಟರ್ನೆಟ್ ಇಲ್ಲ", offline: "ಸಿಗ್ನಲ್ ಬಂದಾಗ ಈ ಲಿಂಕ್ ಮತ್ತೆ ತೆರೆಯಿರಿ.",
  },
};

// --- Small helpers ---------------------------------------------------------------------------

const $ = (id) => document.getElementById(id);
let lang = "en";
const t = (key, values = {}) =>
  (WORDS[lang][key] ?? WORDS.en[key]).replace(/\{(\w+)\}/g, (_, k) => values[k] ?? "");

// localStorage can be missing or throw (private mode, cleared storage). The page still works,
// it just can't survive a reload.
const store = {
  get(key, fallback) { try { const v = localStorage.getItem(key); return v === null ? fallback : JSON.parse(v); } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} },
  del(key) { try { localStorage.removeItem(key); } catch {} },
};

const uid = () => (crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`);
const clock = (ms) => new Date(ms).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });

function metres(a, b) {
  const r = 6371000, rad = Math.PI / 180;
  const dp = (b.lat - a.lat) * rad, dl = (b.lon - a.lon) * rad;
  const h = Math.sin(dp / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dl / 2) ** 2;
  return 2 * r * Math.asin(Math.sqrt(h));
}

// --- State: the link's secret, the shift, the order in progress, and what's not sent yet ---

let token = null;
let state = store.get("shift", { on: false, trip: null });  // trip: {id, platform, order_ref, stage, at}
let queue = store.get("queue", { points: [], events: [] });
let lastFix = null, watchId = null, wakeLock = null, platform = store.get("platform", "swiggy");

const save = () => { store.set("shift", state); store.set("queue", queue); };

function readToken() {
  // The secret comes in the #fragment, which browsers never send to the server. Keep it, then
  // take it out of the address bar so it isn't shown or bookmarked by accident.
  const fromLink = new URLSearchParams(location.hash.slice(1)).get("t");
  if (fromLink) {
    store.set("token", fromLink);
    history.replaceState(null, "", location.pathname);
  }
  return fromLink || store.get("token", null);
}

async function api(method, path, body) {
  const response = await fetch(`../api/shift/${path}`, {
    method,
    headers: { "Authorization": `Bearer ${token}`, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (response.status === 401) { showError("link_bad_t", "link_bad"); throw new Error("401"); }
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}

// --- Screens ---------------------------------------------------------------------------------

function translate() {
  document.documentElement.lang = lang;
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = t(el.dataset.t);
}

function show(id) {
  for (const s of ["error", "consent", "app"]) $(s).hidden = s !== id;
}

function showError(title, text) {
  $("error-title").textContent = t(title);
  $("error-text").textContent = t(text);
  show("error");
}

function renderPlatforms() {
  const box = $("platforms");
  box.replaceChildren(...PLATFORMS.map((p) => {
    const b = document.createElement("button");
    b.className = "chip";
    b.textContent = p === "other" ? "Other" : p[0].toUpperCase() + p.slice(1);
    b.setAttribute("aria-pressed", String(p === platform));
    b.onclick = () => { platform = p; store.set("platform", p); renderPlatforms(); };
    return b;
  }));
}

function render() {
  $("off").hidden = state.on;
  $("on").hidden = !state.on;
  const trip = state.trip;
  $("idle").hidden = !!trip;
  $("trip").hidden = !trip;
  if (trip) {
    const doing = { accepted: "to_restaurant", at_pickup: "at_restaurant", picked_up: "to_customer" }[trip.stage];
    const name = trip.platform === "other" ? "" : trip.platform[0].toUpperCase() + trip.platform.slice(1);
    $("trip-what").textContent = [name, trip.order_ref, t(doing)].filter(Boolean).join(" · ");
    $("trip-now").textContent = trip.stage === "at_pickup"
      ? t("min", { n: Math.floor((Date.now() - trip.at) / 60000) })
      : `${(trip.metres / 1000).toFixed(2)} km`;
    $("trip-since").textContent = t("since", { time: clock(trip.at) });
    $("next").textContent = t(NEXT[trip.stage]);
  }
  const waiting = queue.points.length + queue.events.length;
  $("sync").textContent = state.on || waiting ? (waiting ? t("sync_wait", { n: waiting }) : t("sync_ok")) : "";
}

async function renderTrips() {
  let shifts;
  try { shifts = await api("GET", "shifts?days=1"); } catch { return; }
  const trips = shifts.flatMap((s) => s.trips).reverse();
  const box = $("trips");
  if (!trips.length) {
    box.innerHTML = "";
    const p = document.createElement("p");
    p.className = "empty"; p.textContent = t("no_trips");
    box.append(p);
    return;
  }
  box.replaceChildren(...trips.map((trip) => {
    const row = document.createElement("div");
    row.className = "trip";
    const name = trip.platform ? trip.platform[0].toUpperCase() + trip.platform.slice(1) : "";
    const when = trip.accepted_at ? clock(Date.parse(trip.accepted_at)) : "";
    const left = document.createElement("div");
    left.textContent = [name, trip.order_ref, when].filter(Boolean).join(" · ");
    const right = document.createElement("div");
    right.className = "num";
    const parts = [];
    if (trip.status !== "delivered") parts.push(t(trip.status === "open" ? "open_l" : "cancelled_l"));
    if (trip.pickup?.km != null) parts.push(`${t("to_restaurant_l")} ${Number(trip.pickup.km).toFixed(2)} km`);
    if (trip.drop?.km != null) parts.push(`${t("to_customer_l")} ${Number(trip.drop.km).toFixed(2)} km`);
    if (trip.wait_minutes != null) parts.push(`${t("waited_l")} ${t("min", { n: trip.wait_minutes })}`);
    right.textContent = parts.join(" · ");
    row.append(left, right);
    if ((trip.pickup && !trip.pickup.complete) || (trip.drop && !trip.drop.complete)) {
      const note = document.createElement("small");
      note.textContent = t("gaps");
      row.append(note);
    }
    return row;
  }));
}

// --- GPS, only while on shift ----------------------------------------------------------------

function onFix(pos) {
  const p = { t: Math.round(pos.timestamp), lat: pos.coords.latitude, lon: pos.coords.longitude,
              accuracy: Math.round(pos.coords.accuracy) };
  $("gps-warn").hidden = true;
  if (lastFix && p.t - lastFix.t < KEEP_EVERY_MS && metres(lastFix, p) < KEEP_MOVED_M) return;
  if (state.trip && state.trip.stage !== "at_pickup" && lastFix && p.accuracy <= 50) {
    state.trip.metres += metres(lastFix, p);  // a rough live number; the server's is the real one
  }
  lastFix = p;
  queue.points.push(p);
  save();
  render();
}

function onGpsError(err) {
  $("gps-warn").textContent = t(err.code === err.PERMISSION_DENIED ? "gps_denied" : "gps_weak");
  $("gps-warn").hidden = false;
  if (err.code === err.PERMISSION_DENIED) stopGps();
}

function startGps() {
  if (!("geolocation" in navigator)) {
    $("gps-warn").textContent = t("gps_none");
    $("gps-warn").hidden = false;
    return;
  }
  if (watchId === null) {
    watchId = navigator.geolocation.watchPosition(onFix, onGpsError,
      { enableHighAccuracy: true, maximumAge: 3000, timeout: 30000 });
  }
  keepAwake();
}

function stopGps() {
  if (watchId !== null) navigator.geolocation.clearWatch(watchId);
  watchId = null;
  lastFix = null;
  wakeLock?.release().catch(() => {});
  wakeLock = null;
}

async function keepAwake() {
  // The browser stops GPS when the screen locks, so keep the screen on during a shift.
  try { if ("wakeLock" in navigator && !wakeLock) wakeLock = await navigator.wakeLock.request("screen"); } catch {}
  wakeLock?.addEventListener?.("release", () => { wakeLock = null; });
}

// --- Taps ------------------------------------------------------------------------------------

function tap(kind, extra = {}) {
  queue.events.push({ id: uid(), kind, t: Date.now(), ...extra });
  save();
  flush();
}

function startShift() {
  state.on = true;
  tap("shift_start");
  startGps();
  render();
}

function endShift() {
  if (state.trip) tap("cancelled", { trip_id: state.trip.id });
  state = { on: false, trip: null };
  tap("shift_end");
  stopGps();
  render();
  renderTrips();
}

function accept() {
  const order_ref = $("order-ref").value.trim() || null;
  state.trip = { id: uid(), platform, order_ref, stage: "accepted", at: Date.now(), metres: 0 };
  tap("accepted", { trip_id: state.trip.id, platform, order_ref });
  $("order-ref").value = "";
  render();
}

function next() {
  const trip = state.trip;
  const stage = NEXT[trip.stage];
  tap(stage, { trip_id: trip.id });
  if (stage === "delivered") {
    state.trip = null;
    setTimeout(renderTrips, 1500);
  } else {
    Object.assign(trip, { stage, at: Date.now(), metres: 0 });
  }
  render();
}

function cancel() {
  tap("cancelled", { trip_id: state.trip.id });
  state.trip = null;
  render();
}

// --- Sending what's queued -------------------------------------------------------------------

let sending = false;

async function flush() {
  if (sending || !token || (!queue.points.length && !queue.events.length)) return;
  sending = true;
  const points = queue.points.slice(0, 2000), events = queue.events.slice(0, 200);
  try {
    await api("POST", "sync", { points, events });
    // Only drop what was sent: more may have been queued while the request was out.
    queue.points = queue.points.slice(points.length);
    queue.events = queue.events.slice(events.length);
    save();
  } catch (e) {
    if (e.message === "403") {
      // Consent was withdrawn (maybe on another phone): stop, and keep nothing recorded since.
      stopGps();
      state = { on: false, trip: null };
      queue = { points: [], events: [] };
      save();
      show("consent");
    }
  } finally {
    sending = false;
    render();
  }
}

async function withdraw() {
  if (!confirm(t("confirm_withdraw"))) return;
  stopGps();
  state = { on: false, trip: null };
  queue = { points: [], events: [] };
  save();
  try { await api("DELETE", "data"); } catch { return; }
  showError("withdrawn", "start_again");
}

// --- Start -----------------------------------------------------------------------------------

async function main() {
  token = readToken();
  translate();
  if (!token) return showError("link_bad_t", "link_bad");
  let me;
  try { me = await api("GET", "me"); } catch (e) {
    if (e.message !== "401") showError("offline_t", "offline");
    return;
  }
  lang = WORDS[me.language] ? me.language : "en";
  translate();
  renderPlatforms();

  $("agree").onclick = async () => {
    try { await api("POST", "consent", { version: me.consent_version }); } catch { return; }
    show("app"); render(); renderTrips();
  };
  $("decline").onclick = () => showError("consent_title", "declined");
  $("start").onclick = startShift;
  $("end").onclick = endShift;
  $("accept").onclick = accept;
  $("next").onclick = next;
  $("cancel").onclick = cancel;
  $("withdraw").onclick = withdraw;

  if (!me.consented) {
    // Agreed once under an older text, or never: nothing runs until they agree to this one.
    state = { on: false, trip: null };
    save();
    return show("consent");
  }
  show("app");
  if (state.on) startGps();  // reopened mid-shift
  render();
  renderTrips();
}

setInterval(flush, SEND_EVERY_MS);
setInterval(() => state.trip && render(), 15000);  // keep the waiting minutes ticking
addEventListener("online", flush);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && state.on) { keepAwake(); flush(); }
});
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
main();
