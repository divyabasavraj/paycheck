"""The worker's language for everything PayCheck says in fixed words.

The Explainer's model already writes reports in any language. Everything else (the help
text, "is this correct?", deadlines, "approved, now file it") is fixed wording, and it is
translated here by hand, not by a model at run time. These lines carry amounts, dates and
the words the worker must reply with (YES, SEND), so a model paraphrasing them could change
a deadline or drop the approval word. A table can be checked once and then never drifts.

gettext style: the English sentence is the key. `tr(language, english, **values)` looks it
up and fills in the values; a sentence or language missing from the table stays English,
so nothing breaks while a translation is pending. Hindi comes first (most migrant riders in
Bengaluru), then Bengali and Kannada. Translations need a native speaker's check before the
demo: see docs/PROJECT_LOG.md, Day 9.
"""

import re
from datetime import date

TRANSLATED = ("Hindi", "Bengali", "Kannada")  # every fixed line below exists in these

# Name as the worker sees it, and the code speech tools use.
NATIVE = {"English": "English", "Hindi": "हिंदी", "Bengali": "বাংলা", "Kannada": "ಕನ್ನಡ",
          "Tamil": "தமிழ்", "Telugu": "తెలుగు", "Marathi": "मराठी"}
CODES = {"English": "en", "Hindi": "hi", "Bengali": "bn", "Kannada": "kn",
         "Tamil": "ta", "Telugu": "te", "Marathi": "mr"}

# Unicode block → the language PayCheck assumes for it. Devanagari is also Marathi's
# script, so a Marathi worker who writes in Devanagari keeps Marathi (see script_language).
SCRIPTS = {"Hindi": (0x0900, 0x097F), "Bengali": (0x0980, 0x09FF), "Tamil": (0x0B80, 0x0BFF),
           "Telugu": (0x0C00, 0x0C7F), "Kannada": (0x0C80, 0x0CFF)}

MONTHS = {
    "Hindi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर",
    "Bengali": "জানুয়ারি ফেব্রুয়ারি মার্চ এপ্রিল মে জুন জুলাই আগস্ট সেপ্টেম্বর অক্টোবর নভেম্বর ডিসেম্বর",
    "Kannada": "ಜನವರಿ ಫೆಬ್ರವರಿ ಮಾರ್ಚ್ ಏಪ್ರಿಲ್ ಮೇ ಜೂನ್ ಜುಲೈ ಆಗಸ್ಟ್ ಸೆಪ್ಟೆಂಬರ್ ಅಕ್ಟೋಬರ್ ನವೆಂಬರ್ ಡಿಸೆಂಬರ್",
}
WEEKDAYS = {  # Monday first, like date.weekday()
    "Hindi": "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार",
    "Bengali": "সোমবার মঙ্গলবার বুধবার বৃহস্পতিবার শুক্রবার শনিবার রবিবার",
    "Kannada": "ಸೋಮವಾರ ಮಂಗಳವಾರ ಬುಧವಾರ ಗುರುವಾರ ಶುಕ್ರವಾರ ಶನಿವಾರ ಭಾನುವಾರ",
}
RUPEES = {"English": "rupees", "Hindi": "रुपये", "Bengali": "টাকা", "Kannada": "ರೂಪಾಯಿ"}

HELP = ("Hi, I'm PayCheck. I check whether a delivery app paid you what its own rules say.\n\n"
        "• Send a screenshot of a payout or an order, and I'll check it.\n"
        "• Send your app's rate card screen too, and I'll check your pay against it.\n"
        "• Send HISTORY to see what I've checked and what you're owed.\n"
        "• Send APPEAL and I'll write the complaint for money you're owed.\n"
        "• Send STATUS to see your complaints and their deadlines.\n"
        "• Send TRIPS for a link that logs your km and waiting time during a shift.\n"
        "• Send PAGE for your own private page with your checks, complaints and deadlines.\n"
        "• Send EARNINGS to see what you really make an hour after fuel, by time of day and area.\n"
        "• Send DAYS to count your days toward gig-worker social security.\n"
        "• Send a language name (Hindi, Kannada, Bengali...) to get reports in it.\n"
        "• You can send a voice note instead of typing.")

# English key → {language: translation}. Placeholders ({platform}, {n}...) must match the key.
CATALOG: dict[str, dict[str, str]] = {
    HELP: {
        "Hindi": "नमस्ते, मैं PayCheck हूँ। मैं देखता हूँ कि डिलीवरी ऐप ने आपको उसके अपने नियमों के हिसाब से पूरा पैसा दिया या नहीं।\n\n"
                 "• पेआउट या ऑर्डर का स्क्रीनशॉट भेजें, मैं उसे जाँचूँगा।\n"
                 "• अपने ऐप के रेट कार्ड का स्क्रीनशॉट भी भेजें, मैं आपके पैसे उसी से मिलाऊँगा।\n"
                 "• हिसाब (HISTORY) भेजें: अब तक की जाँच और आपका बकाया देखें।\n"
                 "• शिकायत (APPEAL) भेजें: आपके बकाया पैसे के लिए मैं शिकायत लिख दूँगा।\n"
                 "• स्टेटस (STATUS) भेजें: अपनी शिकायतें और उनकी आख़िरी तारीख़ें देखें।\n"
                 "• ट्रिप (TRIPS) भेजें: शिफ़्ट के दौरान आपके किलोमीटर और इंतज़ार का समय लिखने वाला लिंक पाएँ।\n"
                 "• पेज (PAGE) भेजें: अपनी सारी जाँचें, शिकायतें और आख़िरी तारीख़ें अपने निजी पेज पर देखें।\n"
                 "• कमाई (EARNINGS) भेजें: पेट्रोल का खर्च निकालकर आप घंटे में असल में कितना कमाते हैं, समय और इलाके के हिसाब से देखें।\n"
                 "• दिन (DAYS) भेजें: गिग वर्कर सामाजिक सुरक्षा के लिए अपने काम के दिन गिनें।\n"
                 "• भाषा का नाम भेजें (English, ಕನ್ನಡ, বাংলা...), रिपोर्ट उसी भाषा में मिलेगी।\n"
                 "• लिखने की जगह वॉइस नोट भी भेज सकते हैं।",
        "Bengali": "নমস্কার, আমি PayCheck। ডেলিভারি অ্যাপ তার নিজের নিয়ম অনুযায়ী আপনাকে পুরো টাকা দিয়েছে কি না, আমি তা দেখি।\n\n"
                   "• পেআউট বা অর্ডারের স্ক্রিনশট পাঠান, আমি দেখে দেব।\n"
                   "• আপনার অ্যাপের রেট কার্ডের স্ক্রিনশটও পাঠান, আমি আপনার টাকা সেটা দিয়েই মিলিয়ে দেখব।\n"
                   "• হিসাব (HISTORY) পাঠান: কী কী দেখা হয়েছে আর আপনার কত পাওনা, দেখুন।\n"
                   "• অভিযোগ (APPEAL) পাঠান: আপনার পাওনা টাকার জন্য আমি অভিযোগ লিখে দেব।\n"
                   "• স্ট্যাটাস (STATUS) পাঠান: আপনার অভিযোগ আর তার শেষ তারিখগুলো দেখুন।\n"
                   "• ট্রিপ (TRIPS) পাঠান: শিফটের সময় আপনার কিলোমিটার আর অপেক্ষার সময় লিখে রাখার লিংক পাবেন।\n"
                   "• পেজ (PAGE) পাঠান: আপনার সব হিসাব, অভিযোগ আর শেষ তারিখ আপনার নিজের পেজে দেখুন।\n"
                   "• আয় (EARNINGS) পাঠান: তেলের খরচ বাদ দিয়ে ঘণ্টায় আসলে কত আয় করেন, সময় আর এলাকা অনুযায়ী দেখুন।\n"
                   "• দিন (DAYS) পাঠান: গিগ কর্মীদের সামাজিক সুরক্ষার জন্য আপনার কাজের দিন গুনুন।\n"
                   "• ভাষার নাম পাঠান (English, हिंदी, ಕನ್ನಡ...), রিপোর্ট সেই ভাষায় পাবেন।\n"
                   "• লেখার বদলে ভয়েস নোটও পাঠাতে পারেন।",
        "Kannada": "ನಮಸ್ಕಾರ, ನಾನು PayCheck. ಡೆಲಿವರಿ ಆ್ಯಪ್ ತನ್ನದೇ ನಿಯಮಗಳ ಪ್ರಕಾರ ನಿಮಗೆ ಪೂರ್ತಿ ಹಣ ಕೊಟ್ಟಿದೆಯೇ ಎಂದು ನಾನು ಪರಿಶೀಲಿಸುತ್ತೇನೆ.\n\n"
                   "• ಪೇಔಟ್ ಅಥವಾ ಆರ್ಡರ್‌ನ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಕಳುಹಿಸಿ, ನಾನು ಪರಿಶೀಲಿಸುತ್ತೇನೆ.\n"
                   "• ನಿಮ್ಮ ಆ್ಯಪ್‌ನ ರೇಟ್ ಕಾರ್ಡ್ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಕೂಡ ಕಳುಹಿಸಿ, ನಿಮ್ಮ ಹಣವನ್ನು ಅದರ ಪ್ರಕಾರ ಪರಿಶೀಲಿಸುತ್ತೇನೆ.\n"
                   "• ಲೆಕ್ಕ (HISTORY) ಕಳುಹಿಸಿ: ಇಲ್ಲಿಯವರೆಗಿನ ಪರಿಶೀಲನೆ ಮತ್ತು ನಿಮಗೆ ಬರಬೇಕಾದ ಹಣ ನೋಡಿ.\n"
                   "• ದೂರು (APPEAL) ಕಳುಹಿಸಿ: ನಿಮಗೆ ಬರಬೇಕಾದ ಹಣಕ್ಕೆ ನಾನು ದೂರು ಬರೆದು ಕೊಡುತ್ತೇನೆ.\n"
                   "• ಸ್ಟೇಟಸ್ (STATUS) ಕಳುಹಿಸಿ: ನಿಮ್ಮ ದೂರುಗಳು ಮತ್ತು ಅವುಗಳ ಕೊನೆಯ ದಿನಾಂಕಗಳನ್ನು ನೋಡಿ.\n"
                   "• ಟ್ರಿಪ್ (TRIPS) ಕಳುಹಿಸಿ: ಶಿಫ್ಟ್ ಸಮಯದಲ್ಲಿ ನಿಮ್ಮ ಕಿಲೋಮೀಟರ್ ಮತ್ತು ಕಾಯುವ ಸಮಯವನ್ನು ದಾಖಲಿಸುವ ಲಿಂಕ್ ಪಡೆಯಿರಿ.\n"
                   "• ಪೇಜ್ (PAGE) ಕಳುಹಿಸಿ: ನಿಮ್ಮ ಎಲ್ಲ ಪರಿಶೀಲನೆಗಳು, ದೂರುಗಳು ಮತ್ತು ಕೊನೆಯ ದಿನಾಂಕಗಳನ್ನು ನಿಮ್ಮ ಖಾಸಗಿ ಪೇಜ್‌ನಲ್ಲಿ ನೋಡಿ.\n"
                   "• ಗಳಿಕೆ (EARNINGS) ಕಳುಹಿಸಿ: ಪೆಟ್ರೋಲ್ ಖರ್ಚು ಕಳೆದು ಗಂಟೆಗೆ ನಿಜವಾಗಿ ಎಷ್ಟು ಗಳಿಸುತ್ತೀರಿ, ಸಮಯ ಮತ್ತು ಪ್ರದೇಶದ ಪ್ರಕಾರ ನೋಡಿ.\n"
                   "• ದಿನ (DAYS) ಕಳುಹಿಸಿ: ಗಿಗ್ ಕಾರ್ಮಿಕರ ಸಾಮಾಜಿಕ ಭದ್ರತೆಗಾಗಿ ನಿಮ್ಮ ಕೆಲಸದ ದಿನಗಳನ್ನು ಎಣಿಸಿ.\n"
                   "• ಭಾಷೆಯ ಹೆಸರು ಕಳುಹಿಸಿ (English, हिंदी, বাংলা...), ವರದಿಗಳು ಆ ಭಾಷೆಯಲ್ಲಿ ಬರುತ್ತವೆ.\n"
                   "• ಟೈಪ್ ಮಾಡುವ ಬದಲು ವಾಯ್ಸ್ ನೋಟ್ ಕೂಡ ಕಳುಹಿಸಬಹುದು.",
    },

    # --- Orchestrator ---
    "That file is too big for me. Please send a screenshot, or a shorter voice note.": {
        "Hindi": "यह फ़ाइल मेरे लिए बहुत बड़ी है। कृपया एक स्क्रीनशॉट या छोटा वॉइस नोट भेजिए।",
        "Bengali": "এই ফাইলটা আমার জন্য খুব বড়। একটা স্ক্রিনশট বা ছোট ভয়েস নোট পাঠান।",
        "Kannada": "ಈ ಫೈಲ್ ನನಗೆ ತುಂಬಾ ದೊಡ್ಡದು. ದಯವಿಟ್ಟು ಒಂದು ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಅಥವಾ ಚಿಕ್ಕ ವಾಯ್ಸ್ ನೋಟ್ ಕಳುಹಿಸಿ.",
    },
    "You're sending messages faster than I can check them. Please wait a minute, then send again.": {
        "Hindi": "आप इतनी जल्दी मैसेज भेज रहे हैं कि मैं जाँच नहीं पा रहा। एक मिनट रुकिए, फिर से भेजिए।",
        "Bengali": "আপনি এত তাড়াতাড়ি মেসেজ পাঠাচ্ছেন যে আমি দেখে উঠতে পারছি না। এক মিনিট অপেক্ষা করে আবার পাঠান।",
        "Kannada": "ನಾನು ಪರಿಶೀಲಿಸುವುದಕ್ಕಿಂತ ವೇಗವಾಗಿ ನೀವು ಸಂದೇಶ ಕಳುಹಿಸುತ್ತಿದ್ದೀರಿ. ಒಂದು ನಿಮಿಷ ಕಾಯಿರಿ, ನಂತರ ಮತ್ತೆ ಕಳುಹಿಸಿ.",
    },
    "That's all I can check for you today. Please send the rest tomorrow.": {
        "Hindi": "आज के लिए मैं आपके लिए इतना ही जाँच सकता हूँ। बाकी कल भेजिए।",
        "Bengali": "আজ আপনার জন্য এর বেশি দেখতে পারব না। বাকিগুলো কাল পাঠান।",
        "Kannada": "ಇಂದು ನಾನು ನಿಮಗಾಗಿ ಇಷ್ಟನ್ನೇ ಪರಿಶೀಲಿಸಬಹುದು. ಉಳಿದದ್ದನ್ನು ನಾಳೆ ಕಳುಹಿಸಿ.",
    },
    "Sorry, something went wrong on my side. Please try again in a minute.": {
        "Hindi": "माफ़ कीजिए, मेरी तरफ़ से कुछ गड़बड़ हो गई। एक मिनट बाद फिर से कोशिश करें।",
        "Bengali": "দুঃখিত, আমার দিকে কিছু একটা গোলমাল হয়েছে। এক মিনিট পরে আবার চেষ্টা করুন।",
        "Kannada": "ಕ್ಷಮಿಸಿ, ನನ್ನ ಕಡೆಯಿಂದ ಏನೋ ತಪ್ಪಾಯಿತು. ಒಂದು ನಿಮಿಷದ ನಂತರ ಮತ್ತೆ ಪ್ರಯತ್ನಿಸಿ.",
    },
    "Sorry, I couldn't read that screenshot just now. Please try again in a minute.": {
        "Hindi": "माफ़ कीजिए, अभी मैं वह स्क्रीनशॉट पढ़ नहीं पाया। एक मिनट बाद फिर से भेजें।",
        "Bengali": "দুঃখিত, এখন স্ক্রিনশটটা পড়তে পারলাম না। এক মিনিট পরে আবার পাঠান।",
        "Kannada": "ಕ್ಷಮಿಸಿ, ಈಗ ಆ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಓದಲು ಆಗಲಿಲ್ಲ. ಒಂದು ನಿಮಿಷದ ನಂತರ ಮತ್ತೆ ಕಳುಹಿಸಿ.",
    },
    "Sorry, I couldn't hear that voice note. Please try again, or type your message.": {
        "Hindi": "माफ़ कीजिए, वह वॉइस नोट मैं सुन नहीं पाया। फिर से भेजें, या लिखकर भेजें।",
        "Bengali": "দুঃখিত, ভয়েস নোটটা শুনতে পারলাম না। আবার পাঠান, বা লিখে পাঠান।",
        "Kannada": "ಕ್ಷಮಿಸಿ, ಆ ವಾಯ್ಸ್ ನೋಟ್ ಕೇಳಿಸಲಿಲ್ಲ. ಮತ್ತೆ ಕಳುಹಿಸಿ, ಅಥವಾ ಟೈಪ್ ಮಾಡಿ ಕಳುಹಿಸಿ.",
    },
    "🎤 I heard: “{text}”": {
        "Hindi": "🎤 मैंने सुना: “{text}”",
        "Bengali": "🎤 আমি শুনলাম: “{text}”",
        "Kannada": "🎤 ನನಗೆ ಕೇಳಿಸಿದ್ದು: “{text}”",
    },
    "I'll reply in {language} from now on. Send ENGLISH to switch back.": {
        "Hindi": "अब से मैं {language} में जवाब दूँगा। English में बदलने के लिए ENGLISH भेजें।",
        "Bengali": "এখন থেকে আমি {language}য় উত্তর দেব। ইংরেজিতে ফিরতে ENGLISH পাঠান।",
        "Kannada": "ಇನ್ನು ಮುಂದೆ ನಾನು {language}ದಲ್ಲಿ ಉತ್ತರಿಸುತ್ತೇನೆ. ಇಂಗ್ಲಿಷ್‌ಗೆ ಬದಲಿಸಲು ENGLISH ಕಳುಹಿಸಿ.",
    },
    "OK. I'll write your reports in {language} from now on.": {
        "Hindi": "ठीक है। अब से मैं आपकी रिपोर्ट {language} में लिखूँगा।",
        "Bengali": "ঠিক আছে। এখন থেকে আপনার রিপোর্ট {language}য় লিখব।",
        "Kannada": "ಸರಿ. ಇನ್ನು ಮುಂದೆ ನಿಮ್ಮ ವರದಿಗಳನ್ನು {language}ದಲ್ಲಿ ಬರೆಯುತ್ತೇನೆ.",
    },
    "Sorry, I'm not sure if that means yes or no. Please reply with just YES or NO.": {
        "Hindi": "माफ़ कीजिए, समझ नहीं आया कि यह हाँ है या नहीं। सिर्फ़ हाँ (YES) या नहीं (NO) लिखें।",
        "Bengali": "দুঃখিত, বুঝলাম না এটা হ্যাঁ না না। শুধু হ্যাঁ (YES) বা না (NO) লিখুন।",
        "Kannada": "ಕ್ಷಮಿಸಿ, ಇದು ಹೌದು ಅಥವಾ ಇಲ್ಲ ಎಂದು ಅರ್ಥವಾಗಲಿಲ್ಲ. ಹೌದು (YES) ಅಥವಾ ಇಲ್ಲ (NO) ಎಂದು ಮಾತ್ರ ಬರೆಯಿರಿ.",
    },
    "There's nothing waiting to check. Send me a screenshot of a payout or an order.": {
        "Hindi": "अभी जाँचने के लिए कुछ नहीं है। पेआउट या ऑर्डर का स्क्रीनशॉट भेजें।",
        "Bengali": "এখন দেখার মতো কিছু নেই। পেআউট বা অর্ডারের স্ক্রিনশট পাঠান।",
        "Kannada": "ಈಗ ಪರಿಶೀಲಿಸಲು ಏನೂ ಇಲ್ಲ. ಪೇಔಟ್ ಅಥವಾ ಆರ್ಡರ್‌ನ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಕಳುಹಿಸಿ.",
    },
    "You already sent me this one, so I haven't counted it again. Send HISTORY to see everything I've checked.": {
        "Hindi": "यह आप पहले भेज चुके हैं, इसलिए मैंने इसे दोबारा नहीं गिना। सब देखने के लिए हिसाब (HISTORY) भेजें।",
        "Bengali": "এটা আপনি আগেই পাঠিয়েছেন, তাই আবার গুনিনি। সব দেখতে হিসাব (HISTORY) পাঠান।",
        "Kannada": "ಇದನ್ನು ನೀವು ಮೊದಲೇ ಕಳುಹಿಸಿದ್ದೀರಿ, ಅದಕ್ಕೆ ಮತ್ತೆ ಎಣಿಸಿಲ್ಲ. ಎಲ್ಲವನ್ನೂ ನೋಡಲು ಲೆಕ್ಕ (HISTORY) ಕಳುಹಿಸಿ.",
    },
    "Reply APPEAL and I'll write the complaint to {platform} for you.": {
        "Hindi": "शिकायत (APPEAL) लिखकर भेजें, मैं {platform} के लिए आपकी शिकायत लिख दूँगा।",
        "Bengali": "অভিযোগ (APPEAL) লিখে পাঠান, আমি {platform}-এর কাছে আপনার অভিযোগ লিখে দেব।",
        "Kannada": "ದೂರು (APPEAL) ಎಂದು ಕಳುಹಿಸಿ, ನಾನು {platform}ಗೆ ನಿಮ್ಮ ದೂರು ಬರೆದು ಕೊಡುತ್ತೇನೆ.",
    },
    "OK, I've thrown that draft away. Nothing was sent. Send APPEAL if you want a new one.": {
        "Hindi": "ठीक है, वह ड्राफ़्ट हटा दिया। कुछ भी भेजा नहीं गया। नया चाहिए तो शिकायत (APPEAL) भेजें।",
        "Bengali": "ঠিক আছে, খসড়াটা বাদ দিলাম। কিছুই পাঠানো হয়নি। নতুন চাইলে অভিযোগ (APPEAL) পাঠান।",
        "Kannada": "ಸರಿ, ಆ ಡ್ರಾಫ್ಟ್ ತೆಗೆದುಹಾಕಿದೆ. ಏನೂ ಕಳುಹಿಸಿಲ್ಲ. ಹೊಸದು ಬೇಕಾದರೆ ದೂರು (APPEAL) ಕಳುಹಿಸಿ.",
    },
    "OK, I've thrown that reading away. Please send a clearer screenshot of the whole screen and I'll read it again.": {
        "Hindi": "ठीक है, वह पढ़ाई हटा दी। पूरी स्क्रीन का साफ़ स्क्रीनशॉट भेजें, मैं फिर से पढ़ूँगा।",
        "Bengali": "ঠিক আছে, ওই পড়াটা বাদ দিলাম। পুরো স্ক্রিনের পরিষ্কার স্ক্রিনশট পাঠান, আবার পড়ব।",
        "Kannada": "ಸರಿ, ಆ ಓದನ್ನು ತೆಗೆದುಹಾಕಿದೆ. ಪೂರ್ತಿ ಸ್ಕ್ರೀನ್‌ನ ಸ್ಪಷ್ಟ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಕಳುಹಿಸಿ, ಮತ್ತೆ ಓದುತ್ತೇನೆ.",
    },
    "You have no underpayment waiting for a complaint. Send STATUS to see complaints you've filed.": {
        "Hindi": "शिकायत के लिए कोई कम भुगतान बाकी नहीं है। दर्ज की गई शिकायतें देखने के लिए स्टेटस (STATUS) भेजें।",
        "Bengali": "অভিযোগ করার মতো কোনো কম টাকা বাকি নেই। করা অভিযোগ দেখতে স্ট্যাটাস (STATUS) পাঠান।",
        "Kannada": "ದೂರು ನೀಡಬೇಕಾದ ಕಡಿಮೆ ಪಾವತಿ ಯಾವುದೂ ಬಾಕಿ ಇಲ್ಲ. ಸಲ್ಲಿಸಿದ ದೂರುಗಳನ್ನು ನೋಡಲು ಸ್ಟೇಟಸ್ (STATUS) ಕಳುಹಿಸಿ.",
    },
    "I haven't found money you're owed yet. Send me a payout screenshot first.": {
        "Hindi": "अभी तक मुझे आपका कोई बकाया नहीं मिला। पहले पेआउट का स्क्रीनशॉट भेजें।",
        "Bengali": "এখনও আপনার কোনো পাওনা টাকা পাইনি। আগে পেআউটের স্ক্রিনশট পাঠান।",
        "Kannada": "ಇನ್ನೂ ನಿಮಗೆ ಬರಬೇಕಾದ ಹಣ ಸಿಕ್ಕಿಲ್ಲ. ಮೊದಲು ಪೇಔಟ್ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಕಳುಹಿಸಿ.",
    },
    "There's nothing to escalate. Send APPEAL to start a complaint.": {
        "Hindi": "आगे बढ़ाने के लिए कुछ नहीं है। शिकायत शुरू करने के लिए शिकायत (APPEAL) भेजें।",
        "Bengali": "এগিয়ে নেওয়ার মতো কিছু নেই। অভিযোগ শুরু করতে অভিযোগ (APPEAL) পাঠান।",
        "Kannada": "ಮುಂದಕ್ಕೆ ಕೊಂಡೊಯ್ಯಲು ಏನೂ ಇಲ್ಲ. ದೂರು ಶುರು ಮಾಡಲು ದೂರು (APPEAL) ಕಳುಹಿಸಿ.",
    },
    "Your complaint is already at the last step, the Welfare Board. Its decision is final.": {
        "Hindi": "आपकी शिकायत पहले से आख़िरी चरण, कल्याण बोर्ड (Welfare Board), पर है। उसका फ़ैसला अंतिम है।",
        "Bengali": "আপনার অভিযোগ ইতিমধ্যে শেষ ধাপে, কল্যাণ বোর্ডে (Welfare Board)। তাদের সিদ্ধান্তই চূড়ান্ত।",
        "Kannada": "ನಿಮ್ಮ ದೂರು ಈಗಾಗಲೇ ಕೊನೆಯ ಹಂತ, ಕಲ್ಯಾಣ ಮಂಡಳಿ (Welfare Board)ಯಲ್ಲಿದೆ. ಅದರ ತೀರ್ಮಾನವೇ ಅಂತಿಮ.",
    },
    "Here's a draft complaint for {step}:": {
        "Hindi": "{step} के लिए शिकायत का ड्राफ़्ट (अंग्रेज़ी में, ताकि कंपनी पढ़ सके):",
        "Bengali": "{step}-এর জন্য অভিযোগের খসড়া (ইংরেজিতে, যাতে কোম্পানি পড়তে পারে):",
        "Kannada": "{step}ಗಾಗಿ ದೂರಿನ ಡ್ರಾಫ್ಟ್ (ಕಂಪನಿ ಓದಲು ಇಂಗ್ಲಿಷ್‌ನಲ್ಲಿ):",
    },
    "Nothing has been sent. Read it, then reply SEND to approve it (I'll tell you where to file it and track the deadlines), or NO to throw it away.": {
        "Hindi": "अभी कुछ भेजा नहीं गया है। इसे पढ़ें, फिर मंज़ूरी के लिए भेजो (SEND) लिखें (मैं बताऊँगा कहाँ दर्ज करनी है और तारीख़ों पर नज़र रखूँगा), या हटाने के लिए नहीं (NO)।",
        "Bengali": "এখনও কিছু পাঠানো হয়নি। পড়ে নিন, তারপর অনুমোদনের জন্য পাঠাও (SEND) লিখুন (কোথায় জমা দেবেন বলে দেব আর তারিখগুলো মনে রাখব), বা বাদ দিতে না (NO)।",
        "Kannada": "ಇನ್ನೂ ಏನೂ ಕಳುಹಿಸಿಲ್ಲ. ಓದಿ, ನಂತರ ಒಪ್ಪಿಗೆಗಾಗಿ ಕಳುಹಿಸಿ (SEND) ಎಂದು ಬರೆಯಿರಿ (ಎಲ್ಲಿ ಸಲ್ಲಿಸಬೇಕು ಎಂದು ಹೇಳುತ್ತೇನೆ, ದಿನಾಂಕಗಳನ್ನು ಗಮನಿಸುತ್ತೇನೆ), ಅಥವಾ ತೆಗೆದುಹಾಕಲು ಬೇಡ (NO).",
    },
    "There's no draft waiting. Send APPEAL and I'll write one.": {
        "Hindi": "कोई ड्राफ़्ट बाकी नहीं है। शिकायत (APPEAL) भेजें, मैं लिख दूँगा।",
        "Bengali": "কোনো খসড়া অপেক্ষায় নেই। অভিযোগ (APPEAL) পাঠান, আমি লিখে দেব।",
        "Kannada": "ಯಾವ ಡ್ರಾಫ್ಟ್ ಕೂಡ ಬಾಕಿ ಇಲ್ಲ. ದೂರು (APPEAL) ಕಳುಹಿಸಿ, ನಾನು ಬರೆಯುತ್ತೇನೆ.",
    },
    "Approved. Now file it: {how}": {
        "Hindi": "मंज़ूर। अब इसे दर्ज करें: {how}",
        "Bengali": "অনুমোদিত। এবার জমা দিন: {how}",
        "Kannada": "ಒಪ್ಪಿಗೆ ಆಯಿತು. ಈಗ ಇದನ್ನು ಸಲ್ಲಿಸಿ: {how}",
    },
    "Dates I'm tracking:": {
        "Hindi": "जिन तारीख़ों पर मैं नज़र रख रहा हूँ:",
        "Bengali": "যে তারিখগুলো আমি মনে রাখছি:",
        "Kannada": "ನಾನು ಗಮನಿಸುತ್ತಿರುವ ದಿನಾಂಕಗಳು:",
    },
    "Send STATUS any time. If it isn't fixed, send ESCALATE and I'll write the next complaint.": {
        "Hindi": "कभी भी स्टेटस (STATUS) भेजें। मामला न सुलझे तो आगे (ESCALATE) भेजें, मैं अगली शिकायत लिख दूँगा।",
        "Bengali": "যেকোনো সময় স্ট্যাটাস (STATUS) পাঠান। সমস্যা না মিটলে এগোও (ESCALATE) পাঠান, পরের অভিযোগ লিখে দেব।",
        "Kannada": "ಯಾವಾಗ ಬೇಕಾದರೂ ಸ್ಟೇಟಸ್ (STATUS) ಕಳುಹಿಸಿ. ಸರಿ ಆಗದಿದ್ದರೆ ಮುಂದೆ (ESCALATE) ಕಳುಹಿಸಿ, ಮುಂದಿನ ದೂರು ಬರೆಯುತ್ತೇನೆ.",
    },
    "You haven't filed any complaints yet. Send APPEAL to start one.": {
        "Hindi": "आपने अभी तक कोई शिकायत दर्ज नहीं की है। शुरू करने के लिए शिकायत (APPEAL) भेजें।",
        "Bengali": "আপনি এখনও কোনো অভিযোগ করেননি। শুরু করতে অভিযোগ (APPEAL) পাঠান।",
        "Kannada": "ನೀವು ಇನ್ನೂ ಯಾವ ದೂರೂ ಸಲ್ಲಿಸಿಲ್ಲ. ಶುರು ಮಾಡಲು ದೂರು (APPEAL) ಕಳುಹಿಸಿ.",
    },
    "{platform} {subject}, {amount}: {step}, filed {day}": {
        "Hindi": "{platform} {subject}, {amount}: {step}, {day} को दर्ज",
        "Bengali": "{platform} {subject}, {amount}: {step}, {day} জমা",
        "Kannada": "{platform} {subject}, {amount}: {step}, {day} ಸಲ್ಲಿಸಲಾಗಿದೆ",
    },
    "You have no checks yet. Send me a payout screenshot to start.": {
        "Hindi": "अभी तक कोई जाँच नहीं हुई। शुरू करने के लिए पेआउट का स्क्रीनशॉट भेजें।",
        "Bengali": "এখনও কিছু দেখা হয়নি। শুরু করতে পেআউটের স্ক্রিনশট পাঠান।",
        "Kannada": "ಇನ್ನೂ ಯಾವ ಪರಿಶೀಲನೆಯೂ ಆಗಿಲ್ಲ. ಶುರು ಮಾಡಲು ಪೇಔಟ್ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಕಳುಹಿಸಿ.",
    },
    "I've checked 1 screenshot for you. In total you're owed {owed}.": {
        "Hindi": "मैंने आपका 1 स्क्रीनशॉट जाँचा है। कुल मिलाकर आपका बकाया {owed} है।",
        "Bengali": "আপনার 1টা স্ক্রিনশট দেখেছি। মোট আপনার পাওনা {owed}।",
        "Kannada": "ನಿಮ್ಮ 1 ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಪರಿಶೀಲಿಸಿದ್ದೇನೆ. ಒಟ್ಟು ನಿಮಗೆ ಬರಬೇಕಾದದ್ದು {owed}.",
    },
    "I've checked {n} screenshots for you. In total you're owed {owed}.": {
        "Hindi": "मैंने आपके {n} स्क्रीनशॉट जाँचे हैं। कुल मिलाकर आपका बकाया {owed} है।",
        "Bengali": "আপনার {n}টা স্ক্রিনশট দেখেছি। মোট আপনার পাওনা {owed}।",
        "Kannada": "ನಿಮ್ಮ {n} ಸ್ಕ್ರೀನ್‌ಶಾಟ್‌ಗಳನ್ನು ಪರಿಶೀಲಿಸಿದ್ದೇನೆ. ಒಟ್ಟು ನಿಮಗೆ ಬರಬೇಕಾದದ್ದು {owed}.",
    },
    "{amount} owed": {"Hindi": "{amount} बकाया", "Bengali": "{amount} পাওনা", "Kannada": "{amount} ಬಾಕಿ"},
    "nothing owed": {"Hindi": "कोई बकाया नहीं", "Bengali": "কিছু পাওনা নেই", "Kannada": "ಏನೂ ಬಾಕಿ ಇಲ್ಲ"},
    " (paid {lost} less after a rate cut)": {
        "Hindi": " (रेट घटने के बाद {lost} कम मिला)",
        "Bengali": " (রেট কমার পরে {lost} কম পেয়েছেন)",
        "Kannada": " (ದರ ಕಡಿತದ ನಂತರ {lost} ಕಡಿಮೆ ಸಿಕ್ಕಿದೆ)",
    },

    # --- Deadline lines ---
    "today": {"Hindi": "आज", "Bengali": "আজ", "Kannada": "ಇಂದು"},
    "in 1 day": {"Hindi": "1 दिन में", "Bengali": "1 দিনের মধ্যে", "Kannada": "1 ದಿನದಲ್ಲಿ"},
    "in {n} days": {"Hindi": "{n} दिन में", "Bengali": "{n} দিনের মধ্যে", "Kannada": "{n} ದಿನಗಳಲ್ಲಿ"},
    "passed 1 day ago": {"Hindi": "1 दिन पहले निकल गई", "Bengali": "1 দিন আগে পেরিয়ে গেছে", "Kannada": "1 ದಿನದ ಹಿಂದೆ ಮುಗಿದಿದೆ"},
    "passed {n} days ago": {"Hindi": "{n} दिन पहले निकल गई", "Bengali": "{n} দিন আগে পেরিয়ে গেছে", "Kannada": "{n} ದಿನಗಳ ಹಿಂದೆ ಮುಗಿದಿದೆ"},
    "about ": {"Hindi": "लगभग ", "Bengali": "মোটামুটি ", "Kannada": "ಸುಮಾರು "},
    ". File anyway and ask them to accept it late": {
        "Hindi": "। फिर भी दर्ज करें और देरी माफ़ करने को कहें",
        "Bengali": "। তবুও জমা দিন আর দেরিটা মেনে নিতে বলুন",
        "Kannada": ". ಆದರೂ ಸಲ್ಲಿಸಿ, ತಡವನ್ನು ಒಪ್ಪಿಕೊಳ್ಳಲು ಕೇಳಿ",
    },

    # --- Karnataka ladder (data/escalation/karnataka.json): step names, labels, how to file ---
    "In-app support": {"Hindi": "ऐप के अंदर सपोर्ट", "Bengali": "অ্যাপের ভেতরের সাপোর্ট", "Kannada": "ಆ್ಯಪ್‌ನೊಳಗಿನ ಸಪೋರ್ಟ್"},
    "Internal Dispute Resolution Committee (IDRC)": {
        "Hindi": "आंतरिक विवाद समाधान समिति (IDRC)",
        "Bengali": "অভ্যন্তরীণ বিরোধ নিষ্পত্তি কমিটি (IDRC)",
        "Kannada": "ಆಂತರಿಕ ವಿವಾದ ಪರಿಹಾರ ಸಮಿತಿ (IDRC)",
    },
    "Karnataka Platform Based Gig Workers Welfare Board": {
        "Hindi": "कर्नाटक प्लेटफ़ॉर्म गिग वर्कर्स कल्याण बोर्ड",
        "Bengali": "কর্ণাটক প্ল্যাটফর্ম গিগ কর্মী কল্যাণ বোর্ড",
        "Kannada": "ಕರ್ನಾಟಕ ಪ್ಲಾಟ್‌ಫಾರ್ಮ್ ಆಧಾರಿತ ಗಿಗ್ ಕಾರ್ಮಿಕರ ಕಲ್ಯಾಣ ಮಂಡಳಿ",
    },
    "Last day to complain to the IDRC": {
        "Hindi": "IDRC में शिकायत की आख़िरी तारीख़",
        "Bengali": "IDRC-তে অভিযোগের শেষ দিন",
        "Kannada": "IDRCಗೆ ದೂರು ನೀಡಲು ಕೊನೆಯ ದಿನ",
    },
    "Action Taken Report due": {
        "Hindi": "कार्रवाई रिपोर्ट (Action Taken Report) की तारीख़",
        "Bengali": "গৃহীত ব্যবস্থার রিপোর্ট (Action Taken Report) দেওয়ার দিন",
        "Kannada": "ಕ್ರಮ ಕೈಗೊಂಡ ವರದಿ (Action Taken Report) ಕೊಡಬೇಕಾದ ದಿನ",
    },
    "Final order due": {"Hindi": "अंतिम आदेश की तारीख़", "Bengali": "চূড়ান্ত আদেশের দিন", "Kannada": "ಅಂತಿಮ ಆದೇಶದ ದಿನ"},
    "Last day to take it to the Welfare Board": {
        "Hindi": "कल्याण बोर्ड में ले जाने की आख़िरी तारीख़",
        "Bengali": "কল্যাণ বোর্ডে নিয়ে যাওয়ার শেষ দিন",
        "Kannada": "ಕಲ್ಯಾಣ ಮಂಡಳಿಗೆ ಕೊಂಡೊಯ್ಯಲು ಕೊನೆಯ ದಿನ",
    },
    "Move to the next step if it isn't fixed by": {
        "Hindi": "तब तक न सुलझे तो अगले चरण पर जाएँ",
        "Bengali": "ততদিনে না মিটলে পরের ধাপে যান",
        "Kannada": "ಅಷ್ಟರೊಳಗೆ ಸರಿಯಾಗದಿದ್ದರೆ ಮುಂದಿನ ಹಂತಕ್ಕೆ ಹೋಗಿ",
    },
    "Open Help in the {platform} partner app, start a chat about this payment and paste the message. Keep a screenshot of the ticket number.": {
        "Hindi": "{platform} पार्टनर ऐप में Help खोलें, इस पेमेंट के बारे में चैट शुरू करें और यह मैसेज पेस्ट करें। टिकट नंबर का स्क्रीनशॉट रख लें।",
        "Bengali": "{platform} পার্টনার অ্যাপে Help খুলুন, এই পেমেন্ট নিয়ে চ্যাট শুরু করুন আর মেসেজটা পেস্ট করুন। টিকিট নম্বরের স্ক্রিনশট রেখে দিন।",
        "Kannada": "{platform} ಪಾರ್ಟ್ನರ್ ಆ್ಯಪ್‌ನಲ್ಲಿ Help ತೆರೆಯಿರಿ, ಈ ಪಾವತಿಯ ಬಗ್ಗೆ ಚಾಟ್ ಶುರು ಮಾಡಿ ಮತ್ತು ಈ ಮೆಸೇಜ್ ಪೇಸ್ಟ್ ಮಾಡಿ. ಟಿಕೆಟ್ ನಂಬರ್‌ನ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಇಟ್ಟುಕೊಳ್ಳಿ.",
    },
    "File it in the grievance section of the {platform} partner app (or in person). Ask for a written Action Taken Report and keep the complaint number.": {
        "Hindi": "{platform} पार्टनर ऐप के शिकायत (grievance) सेक्शन में दर्ज करें (या ख़ुद जाकर)। लिखित कार्रवाई रिपोर्ट माँगें और शिकायत नंबर संभालकर रखें।",
        "Bengali": "{platform} পার্টনার অ্যাপের অভিযোগ (grievance) অংশে জমা দিন (বা নিজে গিয়ে)। লিখিত গৃহীত ব্যবস্থার রিপোর্ট চান আর অভিযোগ নম্বর রেখে দিন।",
        "Kannada": "{platform} ಪಾರ್ಟ್ನರ್ ಆ್ಯಪ್‌ನ ಕುಂದುಕೊರತೆ (grievance) ವಿಭಾಗದಲ್ಲಿ ಸಲ್ಲಿಸಿ (ಅಥವಾ ಖುದ್ದಾಗಿ). ಲಿಖಿತ ಕ್ರಮ ಕೈಗೊಂಡ ವರದಿ ಕೇಳಿ, ದೂರಿನ ನಂಬರ್ ಇಟ್ಟುಕೊಳ್ಳಿ.",
    },
    "Send it to the Welfare Board through the state's gig worker grievance portal, with the IDRC complaint number and any reply you got.": {
        "Hindi": "राज्य के गिग वर्कर शिकायत पोर्टल से इसे कल्याण बोर्ड को भेजें, साथ में IDRC शिकायत नंबर और मिला हुआ कोई भी जवाब।",
        "Bengali": "রাজ্যের গিগ কর্মী অভিযোগ পোর্টাল দিয়ে কল্যাণ বোর্ডে পাঠান, সঙ্গে IDRC অভিযোগ নম্বর আর যা উত্তর পেয়েছেন।",
        "Kannada": "ರಾಜ್ಯದ ಗಿಗ್ ಕಾರ್ಮಿಕರ ಕುಂದುಕೊರತೆ ಪೋರ್ಟಲ್ ಮೂಲಕ ಕಲ್ಯಾಣ ಮಂಡಳಿಗೆ ಕಳುಹಿಸಿ, ಜೊತೆಗೆ IDRC ದೂರಿನ ನಂಬರ್ ಮತ್ತು ಸಿಕ್ಕ ಉತ್ತರ.",
    },

    # --- Evidence: "is this what your screen says?" ---
    "I couldn't read this screenshot. {reason} Please send a clearer photo: the whole screen, in focus, without glare.": {
        "Hindi": "मैं यह स्क्रीनशॉट पढ़ नहीं पाया। {reason} कृपया साफ़ फ़ोटो भेजें: पूरी स्क्रीन, फ़ोकस में, बिना चमक के।",
        "Bengali": "স্ক্রিনশটটা পড়তে পারলাম না। {reason} পরিষ্কার ছবি পাঠান: পুরো স্ক্রিন, ফোকাসে, ঝলক ছাড়া।",
        "Kannada": "ಈ ಸ್ಕ್ರೀನ್‌ಶಾಟ್ ಓದಲು ಆಗಲಿಲ್ಲ. {reason} ಸ್ಪಷ್ಟ ಫೋಟೋ ಕಳುಹಿಸಿ: ಪೂರ್ತಿ ಸ್ಕ್ರೀನ್, ಫೋಕಸ್‌ನಲ್ಲಿ, ಹೊಳಪು ಇಲ್ಲದೆ.",
    },
    "Here's what I read from your {platform} payout ({start} – {end}):": {
        "Hindi": "आपके {platform} पेआउट ({start} – {end}) में मैंने यह पढ़ा:",
        "Bengali": "আপনার {platform} পেআউট ({start} – {end}) থেকে এটা পড়লাম:",
        "Kannada": "ನಿಮ್ಮ {platform} ಪೇಔಟ್‌ನಲ್ಲಿ ({start} – {end}) ನಾನು ಓದಿದ್ದು:",
    },
    "Here's what I read from your {platform} order {order} ({day}, {time}):": {
        "Hindi": "आपके {platform} ऑर्डर {order} ({day}, {time}) में मैंने यह पढ़ा:",
        "Bengali": "আপনার {platform} অর্ডার {order} ({day}, {time}) থেকে এটা পড়লাম:",
        "Kannada": "ನಿಮ್ಮ {platform} ಆರ್ಡರ್ {order} ({day}, {time}) ನಲ್ಲಿ ನಾನು ಓದಿದ್ದು:",
    },
    "Orders": {"Hindi": "ऑर्डर", "Bengali": "অর্ডার", "Kannada": "ಆರ್ಡರ್‌ಗಳು"},
    "Order earnings": {"Hindi": "ऑर्डर की कमाई", "Bengali": "অর্ডারের আয়", "Kannada": "ಆರ್ಡರ್ ಗಳಿಕೆ"},
    "Bonus – {name}: {done}/{target} orders, promised {promised}, paid {paid}": {
        "Hindi": "बोनस – {name}: {done}/{target} ऑर्डर, वादा {promised}, मिला {paid}",
        "Bengali": "বোনাস – {name}: {done}/{target} অর্ডার, কথা ছিল {promised}, পেয়েছেন {paid}",
        "Kannada": "ಬೋನಸ್ – {name}: {done}/{target} ಆರ್ಡರ್, ಭರವಸೆ {promised}, ಸಿಕ್ಕಿದ್ದು {paid}",
    },
    "Deducted – {name}: {amount}": {
        "Hindi": "कटौती – {name}: {amount}", "Bengali": "কাটা হয়েছে – {name}: {amount}", "Kannada": "ಕಡಿತ – {name}: {amount}",
    },
    " (no reason given)": {"Hindi": " (कोई कारण नहीं बताया)", "Bengali": " (কোনো কারণ বলা নেই)", "Kannada": " (ಯಾವ ಕಾರಣವೂ ಕೊಟ್ಟಿಲ್ಲ)"},
    "Net paid": {"Hindi": "कुल मिला", "Bengali": "মোট পেয়েছেন", "Kannada": "ಒಟ್ಟು ಸಿಕ್ಕಿದ್ದು"},
    "Trip": {"Hindi": "सफ़र", "Bengali": "যাত্রা", "Kannada": "ಪ್ರಯಾಣ"},
    "pickup {km} km": {"Hindi": "पिकअप {km} km", "Bengali": "পিকআপ {km} km", "Kannada": "ಪಿಕಪ್ {km} km"},
    "drop {km} km": {"Hindi": "ड्रॉप {km} km", "Bengali": "ড্রপ {km} km", "Kannada": "ಡ್ರಾಪ್ {km} km"},
    "waited {minutes} min": {"Hindi": "{minutes} मिनट इंतज़ार", "Bengali": "{minutes} মিনিট অপেক্ষা", "Kannada": "{minutes} ನಿಮಿಷ ಕಾಯುವಿಕೆ"},
    "Base pay": {"Hindi": "बेस पे", "Bengali": "বেস পে", "Kannada": "ಬೇಸ್ ಪೇ"},
    "Distance pay": {"Hindi": "दूरी का पैसा", "Bengali": "দূরত্বের টাকা", "Kannada": "ದೂರದ ಹಣ"},
    "Waiting pay": {"Hindi": "इंतज़ार का पैसा", "Bengali": "অপেক্ষার টাকা", "Kannada": "ಕಾಯುವಿಕೆಯ ಹಣ"},
    "Surge": {"Hindi": "सर्ज", "Bengali": "সার্জ", "Kannada": "ಸರ್ಜ್"},
    "Tip": {"Hindi": "टिप", "Bengali": "টিপ", "Kannada": "ಟಿಪ್"},
    "Total": {"Hindi": "कुल", "Bengali": "মোট", "Kannada": "ಒಟ್ಟು"},
    "Please check:": {"Hindi": "कृपया देख लें:", "Bengali": "একবার দেখে নিন:", "Kannada": "ದಯವಿಟ್ಟು ಪರಿಶೀಲಿಸಿ:"},
    "Here's what I read from your {platform} rate card (from {day}):": {
        "Hindi": "आपके {platform} रेट कार्ड में मैंने यह पढ़ा ({day} से):",
        "Bengali": "আপনার {platform} রেট কার্ডে আমি এটা পড়লাম ({day} থেকে):",
        "Kannada": "ನಿಮ್ಮ {platform} ರೇಟ್ ಕಾರ್ಡ್‌ನಲ್ಲಿ ನಾನು ಓದಿದ್ದು ಇದು ({day} ರಿಂದ):",
    },
    "Minimum per order: {amount}": {
        "Hindi": "हर ऑर्डर पर कम से कम: {amount}",
        "Bengali": "প্রতি অর্ডারে কমপক্ষে: {amount}",
        "Kannada": "ಪ್ರತಿ ಆರ್ಡರ್‌ಗೆ ಕನಿಷ್ಠ: {amount}",
    },
    "Pay per km: {amount}, for pickup and drop distance": {
        "Hindi": "हर किमी पर: {amount}, पिकअप और ड्रॉप दोनों की दूरी के लिए",
        "Bengali": "প্রতি কিমিতে: {amount}, পিকআপ আর ড্রপ দুটোর দূরত্বের জন্য",
        "Kannada": "ಪ್ರತಿ ಕಿಮೀಗೆ: {amount}, ಪಿಕಪ್ ಮತ್ತು ಡ್ರಾಪ್ ಎರಡರ ದೂರಕ್ಕೆ",
    },
    "Pay per km: {amount}, for drop distance": {
        "Hindi": "हर किमी पर: {amount}, ड्रॉप की दूरी के लिए",
        "Bengali": "প্রতি কিমিতে: {amount}, ড্রপের দূরত্বের জন্য",
        "Kannada": "ಪ್ರತಿ ಕಿಮೀಗೆ: {amount}, ಡ್ರಾಪ್ ದೂರಕ್ಕೆ",
    },
    "Long-distance return pay: {amount} for drops over {km} km": {
        "Hindi": "लंबी दूरी की वापसी का पैसा: {km} किमी से लंबे ड्रॉप पर {amount}",
        "Bengali": "দূরের ফেরার টাকা: {km} কিমির বেশি ড্রপে {amount}",
        "Kannada": "ದೂರದ ವಾಪಸಾತಿ ಹಣ: {km} ಕಿಮೀಗಿಂತ ಉದ್ದದ ಡ್ರಾಪ್‌ಗೆ {amount}",
    },
    "Waiting pay: {amount} a minute after the first {minutes} minutes": {
        "Hindi": "इंतज़ार का पैसा: पहले {minutes} मिनट के बाद हर मिनट {amount}",
        "Bengali": "অপেক্ষার টাকা: প্রথম {minutes} মিনিটের পর প্রতি মিনিটে {amount}",
        "Kannada": "ಕಾಯುವ ಹಣ: ಮೊದಲ {minutes} ನಿಮಿಷಗಳ ನಂತರ ಪ್ರತಿ ನಿಮಿಷಕ್ಕೆ {amount}",
    },
    "Waiting pay: {amount} a minute": {
        "Hindi": "इंतज़ार का पैसा: हर मिनट {amount}",
        "Bengali": "অপেক্ষার টাকা: প্রতি মিনিটে {amount}",
        "Kannada": "ಕಾಯುವ ಹಣ: ಪ್ರತಿ ನಿಮಿಷಕ್ಕೆ {amount}",
    },
    "Saved. I'll check your {platform} pay from {day} on against this rate card from your app.": {
        "Hindi": "सेव कर लिया। {day} से आपके {platform} के पैसे की जाँच मैं आपके ऐप के इसी रेट कार्ड से करूँगा।",
        "Bengali": "সেভ করে রাখলাম। {day} থেকে আপনার {platform}-এর টাকা আমি আপনার অ্যাপের এই রেট কার্ড দিয়েই মিলিয়ে দেখব।",
        "Kannada": "ಉಳಿಸಿದ್ದೇನೆ. {day} ರಿಂದ ನಿಮ್ಮ {platform} ಹಣವನ್ನು ನಿಮ್ಮ ಆ್ಯಪ್‌ನ ಈ ರೇಟ್ ಕಾರ್ಡ್ ಪ್ರಕಾರ ಪರಿಶೀಲಿಸುತ್ತೇನೆ.",
    },
    "Is this correct? Reply YES, or tell me what's different.": {
        "Hindi": "क्या यह सही है? हाँ (YES) लिखें, या बताएँ क्या अलग है।",
        "Bengali": "এটা কি ঠিক? হ্যাঁ (YES) লিখুন, বা বলুন কী আলাদা।",
        "Kannada": "ಇದು ಸರಿಯೇ? ಹೌದು (YES) ಎಂದು ಬರೆಯಿರಿ, ಅಥವಾ ಏನು ಬೇರೆ ಇದೆ ಎಂದು ತಿಳಿಸಿ.",
    },

    # --- Explainer's template (used when the model's report fails its checks) ---
    "I checked your {platform} {subject}. {platform} owes you {owed}.": {
        "Hindi": "मैंने आपका {platform} {subject} जाँचा। {platform} पर आपका {owed} बकाया है।",
        "Bengali": "আপনার {platform} {subject} দেখলাম। {platform}-এর কাছে আপনার {owed} পাওনা।",
        "Kannada": "ನಿಮ್ಮ {platform} {subject} ಪರಿಶೀಲಿಸಿದೆ. {platform} ನಿಮಗೆ {owed} ಕೊಡಬೇಕು.",
    },
    "Paid less than the rules say (you can appeal these, and I can help write it):": {
        "Hindi": "नियमों से कम पैसा मिला (इसकी शिकायत कर सकते हैं, मैं लिखने में मदद करूँगा):",
        "Bengali": "নিয়মের চেয়ে কম টাকা পেয়েছেন (এর জন্য অভিযোগ করতে পারেন, আমি লিখে দেব):",
        "Kannada": "ನಿಯಮಕ್ಕಿಂತ ಕಡಿಮೆ ಹಣ ಸಿಕ್ಕಿದೆ (ಇದಕ್ಕೆ ದೂರು ನೀಡಬಹುದು, ನಾನು ಬರೆಯಲು ಸಹಾಯ ಮಾಡುತ್ತೇನೆ):",
    },
    "Rule": {"Hindi": "नियम", "Bengali": "নিয়ম", "Kannada": "ನಿಯಮ"},
    "I checked your {platform} {subject}. You were paid what the current rules say.": {
        "Hindi": "मैंने आपका {platform} {subject} जाँचा। आपको अभी के नियमों के हिसाब से पूरा पैसा मिला है।",
        "Bengali": "আপনার {platform} {subject} দেখলাম। এখনকার নিয়ম অনুযায়ী পুরো টাকা পেয়েছেন।",
        "Kannada": "ನಿಮ್ಮ {platform} {subject} ಪರಿಶೀಲಿಸಿದೆ. ಈಗಿನ ನಿಯಮದ ಪ್ರಕಾರ ಪೂರ್ತಿ ಹಣ ಸಿಕ್ಕಿದೆ.",
    },
    "I checked your {platform} {subject} and found nothing wrong.": {
        "Hindi": "मैंने आपका {platform} {subject} जाँचा, कुछ गड़बड़ नहीं मिली।",
        "Bengali": "আপনার {platform} {subject} দেখলাম, কোনো গোলমাল পাইনি।",
        "Kannada": "ನಿಮ್ಮ {platform} {subject} ಪರಿಶೀಲಿಸಿದೆ, ಏನೂ ತಪ್ಪು ಕಾಣಲಿಲ್ಲ.",
    },
    "Rules that got worse (not a mistake, so not something to appeal alone; I'm counting it together with other workers' reports):": {
        "Hindi": "जो नियम ख़राब हुए (यह ग़लती नहीं है, इसलिए अकेले शिकायत नहीं बनती; मैं इसे दूसरे वर्करों की रिपोर्ट के साथ गिन रहा हूँ):",
        "Bengali": "যে নিয়মগুলো খারাপ হয়েছে (এটা ভুল নয়, তাই একা অভিযোগ হয় না; অন্য কর্মীদের রিপোর্টের সঙ্গে এটা গুনছি):",
        "Kannada": "ಕೆಟ್ಟದಾದ ನಿಯಮಗಳು (ಇದು ತಪ್ಪಲ್ಲ, ಹಾಗಾಗಿ ಒಬ್ಬರೇ ದೂರು ನೀಡಲಾಗದು; ಬೇರೆ ಕಾರ್ಮಿಕರ ವರದಿಗಳ ಜೊತೆ ಇದನ್ನು ಎಣಿಸುತ್ತಿದ್ದೇನೆ):",
    },
    "Here's your private shift link. Open it on this phone when you start a shift: for every order it logs how far you ride and how long you wait, so I can check your km and waiting pay. Nothing is recorded until you agree on the first screen.": {
        "Hindi": "यह आपका निजी शिफ़्ट लिंक है। शिफ़्ट शुरू करते समय इसे इसी फ़ोन पर खोलें: यह हर ऑर्डर में आप कितने किलोमीटर चले और कितना इंतज़ार किया, यह लिखता है, ताकि मैं किलोमीटर और इंतज़ार का पैसा जाँच सकूँ। पहली स्क्रीन पर आपकी मंज़ूरी के बिना कुछ भी रिकॉर्ड नहीं होता।",
        "Bengali": "এটা আপনার নিজের শিফট লিংক। শিফট শুরু করার সময় এই ফোনেই খুলুন: প্রতিটা অর্ডারে আপনি কত কিলোমিটার গেলেন আর কতক্ষণ অপেক্ষা করলেন, এটা লিখে রাখে, যাতে আমি কিলোমিটার আর অপেক্ষার টাকা মিলিয়ে দেখতে পারি। প্রথম স্ক্রিনে আপনি রাজি না হলে কিছুই রেকর্ড হয় না।",
        "Kannada": "ಇದು ನಿಮ್ಮ ಖಾಸಗಿ ಶಿಫ್ಟ್ ಲಿಂಕ್. ಶಿಫ್ಟ್ ಶುರು ಮಾಡುವಾಗ ಇದನ್ನು ಇದೇ ಫೋನ್‌ನಲ್ಲಿ ತೆರೆಯಿರಿ: ಪ್ರತಿ ಆರ್ಡರ್‌ನಲ್ಲಿ ನೀವು ಎಷ್ಟು ಕಿಲೋಮೀಟರ್ ಹೋದಿರಿ ಮತ್ತು ಎಷ್ಟು ಹೊತ್ತು ಕಾದಿರಿ ಎಂದು ಇದು ದಾಖಲಿಸುತ್ತದೆ, ಹಾಗಾಗಿ ನಾನು ಕಿಲೋಮೀಟರ್ ಮತ್ತು ಕಾಯುವ ಹಣವನ್ನು ಪರಿಶೀಲಿಸಬಹುದು. ಮೊದಲ ಸ್ಕ್ರೀನ್‌ನಲ್ಲಿ ನೀವು ಒಪ್ಪುವವರೆಗೆ ಏನೂ ದಾಖಲಾಗುವುದಿಲ್ಲ.",
    },
    "Here's your private page: everything I've checked for you, what you're owed, and your complaints with their deadlines.": {
        "Hindi": "यह आपका निजी पेज है: मैंने आपके लिए जो कुछ जाँचा, आपका कितना बकाया है, और आपकी शिकायतें उनकी आख़िरी तारीख़ों के साथ।",
        "Bengali": "এটা আপনার নিজের পেজ: আমি আপনার জন্য যা যা দেখেছি, আপনার কত পাওনা, আর আপনার অভিযোগ তাদের শেষ তারিখ সহ।",
        "Kannada": "ಇದು ನಿಮ್ಮ ಖಾಸಗಿ ಪೇಜ್: ನಾನು ನಿಮಗಾಗಿ ಪರಿಶೀಲಿಸಿದ ಎಲ್ಲವೂ, ನಿಮಗೆ ಎಷ್ಟು ಬಾಕಿ ಇದೆ, ಮತ್ತು ನಿಮ್ಮ ದೂರುಗಳು ಅವುಗಳ ಕೊನೆಯ ದಿನಾಂಕಗಳೊಂದಿಗೆ.",
    },
    "Don't share this link: it opens your pay and complaints. Send PAGE again for a new one, and the old one stops working.": {
        "Hindi": "यह लिंक किसी को न भेजें, इससे आपकी कमाई और शिकायतें खुलती हैं। नया लिंक चाहिए तो फिर से PAGE भेजें, पुराना बंद हो जाएगा।",
        "Bengali": "এই লিংক কাউকে পাঠাবেন না, এতে আপনার টাকার হিসাব আর অভিযোগ খোলে। নতুন লিংক চাইলে আবার PAGE পাঠান, পুরোনোটা বন্ধ হয়ে যাবে।",
        "Kannada": "ಈ ಲಿಂಕ್ ಅನ್ನು ಯಾರಿಗೂ ಕಳುಹಿಸಬೇಡಿ, ಇದರಿಂದ ನಿಮ್ಮ ಹಣ ಮತ್ತು ದೂರುಗಳು ತೆರೆಯುತ್ತವೆ. ಹೊಸ ಲಿಂಕ್ ಬೇಕಾದರೆ ಮತ್ತೆ PAGE ಕಳುಹಿಸಿ, ಹಳೆಯದು ನಿಲ್ಲುತ್ತದೆ.",
    },
    "Don't share this link: it opens your trips. Send TRIPS again for a new one, and the old one stops working.": {
        "Hindi": "यह लिंक किसी को न भेजें, इससे आपकी ट्रिप खुलती हैं। नया लिंक चाहिए तो फिर से TRIPS भेजें, पुराना बंद हो जाएगा।",
        "Bengali": "এই লিংক কাউকে পাঠাবেন না, এতে আপনার ট্রিপ খোলে। নতুন লিংক চাইলে আবার TRIPS পাঠান, পুরোনোটা বন্ধ হয়ে যাবে।",
        "Kannada": "ಈ ಲಿಂಕ್ ಅನ್ನು ಯಾರಿಗೂ ಕಳುಹಿಸಬೇಡಿ, ಇದರಿಂದ ನಿಮ್ಮ ಟ್ರಿಪ್‌ಗಳು ತೆರೆಯುತ್ತವೆ. ಹೊಸ ಲಿಂಕ್ ಬೇಕಾದರೆ ಮತ್ತೆ TRIPS ಕಳುಹಿಸಿ, ಹಳೆಯದು ನಿಲ್ಲುತ್ತದೆ.",
    },
    # --- Coach (Day 14) ---
    "I need your trips and your pay to work this out. Send TRIPS for the shift logger, and send a screenshot of each order's pay.": {
        "Hindi": 'इसका हिसाब लगाने के लिए मुझे आपकी ट्रिप और आपकी कमाई चाहिए। शिफ़्ट लॉगर के लिए TRIPS भेजें, और हर ऑर्डर की कमाई का स्क्रीनशॉट भेजें।',
        "Bengali": 'এটা হিসাব করতে আপনার ট্রিপ আর আয়ের তথ্য লাগবে। শিফট লগারের জন্য TRIPS পাঠান, আর প্রতিটা অর্ডারের আয়ের স্ক্রিনশট পাঠান।',
        "Kannada": 'ಇದನ್ನು ಲೆಕ್ಕ ಹಾಕಲು ನಿಮ್ಮ ಟ್ರಿಪ್\u200cಗಳು ಮತ್ತು ನಿಮ್ಮ ಗಳಿಕೆ ಬೇಕು. ಶಿಫ್ಟ್ ಲಾಗರ್\u200cಗಾಗಿ TRIPS ಕಳುಹಿಸಿ, ಮತ್ತು ಪ್ರತಿ ಆರ್ಡರ್\u200cನ ಗಳಿಕೆಯ ಸ್ಕ್ರೀನ್\u200cಶಾಟ್ ಕಳುಹಿಸಿ.',
    },
    "{n} logged orders had no screenshot of their pay, so they aren't counted yet.": {
        "Hindi": '{n} लॉग किए गए ऑर्डर की कमाई का स्क्रीनशॉट नहीं मिला, इसलिए वे अभी गिने नहीं गए।',
        "Bengali": 'লগ করা {n}টা অর্ডারের আয়ের স্ক্রিনশট নেই, তাই সেগুলো এখনও গোনা হয়নি।',
        "Kannada": 'ದಾಖಲಾದ {n} ಆರ್ಡರ್\u200cಗಳ ಗಳಿಕೆಯ ಸ್ಕ್ರೀನ್\u200cಶಾಟ್ ಇಲ್ಲ, ಹಾಗಾಗಿ ಅವನ್ನು ಇನ್ನೂ ಎಣಿಸಿಲ್ಲ.',
    },
    "What you made in the last {days} days, after fuel at about {fuel} a km. Each order counts the time from your previous delivery (or the start of your shift) to this one. Bonuses aren't included.": {
        "Hindi": 'पिछले {days} दिनों में पेट्रोल का खर्च (लगभग {fuel} प्रति किलोमीटर) निकालकर आपकी कमाई। हर ऑर्डर में पिछली डिलीवरी (या शिफ़्ट शुरू होने) से इस डिलीवरी तक का समय गिना गया है। बोनस शामिल नहीं हैं।',
        "Bengali": 'গত {days} দিনে তেলের খরচ (কিলোমিটারে প্রায় {fuel}) বাদ দিয়ে আপনার আয়। প্রতিটা অর্ডারে আগের ডেলিভারি (বা শিফট শুরু) থেকে এই ডেলিভারি পর্যন্ত সময় ধরা হয়েছে। বোনাস ধরা হয়নি।',
        "Kannada": 'ಕಳೆದ {days} ದಿನಗಳಲ್ಲಿ ಪೆಟ್ರೋಲ್ ಖರ್ಚು (ಕಿಲೋಮೀಟರ್\u200cಗೆ ಸುಮಾರು {fuel}) ಕಳೆದು ನಿಮ್ಮ ಗಳಿಕೆ. ಪ್ರತಿ ಆರ್ಡರ್\u200cಗೆ ಹಿಂದಿನ ಡೆಲಿವರಿಯಿಂದ (ಅಥವಾ ಶಿಫ್ಟ್ ಶುರುವಿನಿಂದ) ಈ ಡೆಲಿವರಿಯವರೆಗಿನ ಸಮಯ ಎಣಿಸಲಾಗಿದೆ. ಬೋನಸ್ ಸೇರಿಲ್ಲ.',
    },
    'Overall: {rate} an hour from {orders} orders ({pay} pay, {fuel} fuel).': {
        "Hindi": 'कुल मिलाकर: {orders} ऑर्डर से {rate} प्रति घंटा (कमाई {pay}, पेट्रोल {fuel})।',
        "Bengali": 'সব মিলিয়ে: {orders}টা অর্ডার থেকে ঘণ্টায় {rate} (আয় {pay}, তেল {fuel})।',
        "Kannada": 'ಒಟ್ಟು: {orders} ಆರ್ಡರ್\u200cಗಳಿಂದ ಗಂಟೆಗೆ {rate} (ಗಳಿಕೆ {pay}, ಪೆಟ್ರೋಲ್ {fuel}).',
    },
    'By time of day:': {
        "Hindi": 'दिन के समय के हिसाब से:',
        "Bengali": 'দিনের সময় অনুযায়ী:',
        "Kannada": 'ದಿನದ ಸಮಯದ ಪ್ರಕಾರ:',
    },
    'By the area you picked up from:': {
        "Hindi": 'जिस इलाके से ऑर्डर उठाया, उसके हिसाब से:',
        "Bengali": 'যে এলাকা থেকে অর্ডার তুলেছেন, সেই অনুযায়ী:',
        "Kannada": 'ನೀವು ಆರ್ಡರ್ ಎತ್ತಿದ ಪ್ರದೇಶದ ಪ್ರಕಾರ:',
    },
    'Your best time so far: {slot}.': {
        "Hindi": 'अब तक आपका सबसे अच्छा समय: {slot}।',
        "Bengali": 'এখন পর্যন্ত আপনার সেরা সময়: {slot}।',
        "Kannada": 'ಇಲ್ಲಿಯವರೆಗೆ ನಿಮ್ಮ ಅತ್ಯುತ್ತಮ ಸಮಯ: {slot}.',
    },
    '{name}: {rate} an hour ({orders} orders)': {
        "Hindi": '{name}: {rate} प्रति घंटा ({orders} ऑर्डर)',
        "Bengali": '{name}: ঘণ্টায় {rate} ({orders}টা অর্ডার)',
        "Kannada": '{name}: ಗಂಟೆಗೆ {rate} ({orders} ಆರ್ಡರ್\u200cಗಳು)',
    },
    'morning (6–11)': {
        "Hindi": 'सुबह (6–11)',
        "Bengali": 'সকাল (6–11)',
        "Kannada": 'ಬೆಳಿಗ್ಗೆ (6–11)',
    },
    'lunch (11–3)': {
        "Hindi": 'लंच (11–3)',
        "Bengali": 'দুপুরের খাবার (11–3)',
        "Kannada": 'ಮಧ್ಯಾಹ್ನದ ಊಟ (11–3)',
    },
    'afternoon (3–7)': {
        "Hindi": 'दोपहर (3–7)',
        "Bengali": 'বিকেল (3–7)',
        "Kannada": 'ಮಧ್ಯಾಹ್ನ (3–7)',
    },
    'dinner (7–11)': {
        "Hindi": 'डिनर (7–11)',
        "Bengali": 'রাতের খাবার (7–11)',
        "Kannada": 'ರಾತ್ರಿ ಊಟ (7–11)',
    },
    'late night (11–6)': {
        "Hindi": 'देर रात (11–6)',
        "Bengali": 'গভীর রাত (11–6)',
        "Kannada": 'ತಡರಾತ್ರಿ (11–6)',
    },
    'elsewhere': {
        "Hindi": 'दूसरी जगह',
        "Bengali": 'অন্য জায়গা',
        "Kannada": 'ಬೇರೆ ಕಡೆ',
    },
    "Register on e-Shram if you haven't yet: it's free, and these benefits reach you through it. Go to {url} or call {phone} (Monday to Saturday, 8am to 8pm, in Hindi, Bengali, Kannada and more). You need your Aadhaar.": {
        "Hindi": 'अगर अभी तक नहीं किया है तो ई-श्रम पर रजिस्टर करें: यह मुफ़्त है, और ये फ़ायदे इसी के ज़रिए मिलते हैं। {url} पर जाएँ या {phone} पर कॉल करें (सोमवार से शनिवार, सुबह 8 से रात 8 बजे तक, हिंदी, बांग्ला, कन्नड़ और दूसरी भाषाओं में)। आधार चाहिए।',
        "Bengali": 'এখনও না করে থাকলে ই-শ্রমে নাম লেখান: এটা বিনামূল্যে, আর এই সুবিধাগুলো এর মাধ্যমেই আসে। {url}-এ যান বা {phone} নম্বরে ফোন করুন (সোমবার থেকে শনিবার, সকাল 8টা থেকে রাত 8টা, হিন্দি, বাংলা, কন্নড় আর অন্য ভাষায়)। আধার লাগবে।',
        "Kannada": 'ಇನ್ನೂ ಮಾಡಿಲ್ಲದಿದ್ದರೆ ಇ-ಶ್ರಮ್\u200cನಲ್ಲಿ ನೋಂದಾಯಿಸಿ: ಇದು ಉಚಿತ, ಮತ್ತು ಈ ಸೌಲಭ್ಯಗಳು ಇದರ ಮೂಲಕವೇ ಸಿಗುತ್ತವೆ. {url} ಗೆ ಹೋಗಿ ಅಥವಾ {phone} ಗೆ ಕರೆ ಮಾಡಿ (ಸೋಮವಾರದಿಂದ ಶನಿವಾರ, ಬೆಳಿಗ್ಗೆ 8 ರಿಂದ ರಾತ್ರಿ 8, ಹಿಂದಿ, ಬಂಗಾಳಿ, ಕನ್ನಡ ಮತ್ತು ಇತರ ಭಾಷೆಗಳಲ್ಲಿ). ನಿಮ್ಮ ಆಧಾರ್ ಬೇಕು.',
    },
    "I haven't seen any days of work since {day}. Send TRIPS to log your shifts, or send your order screenshots.": {
        "Hindi": '{day} से मुझे काम का कोई दिन नहीं दिखा। अपनी शिफ़्ट लॉग करने के लिए TRIPS भेजें, या अपने ऑर्डर के स्क्रीनशॉट भेजें।',
        "Bengali": '{day} থেকে কাজের কোনো দিন দেখিনি। শিফট লগ করতে TRIPS পাঠান, বা অর্ডারের স্ক্রিনশট পাঠান।',
        "Kannada": '{day} ರಿಂದ ಕೆಲಸದ ಯಾವ ದಿನವೂ ಕಾಣಲಿಲ್ಲ. ನಿಮ್ಮ ಶಿಫ್ಟ್\u200cಗಳನ್ನು ದಾಖಲಿಸಲು TRIPS ಕಳುಹಿಸಿ, ಅಥವಾ ಆರ್ಡರ್ ಸ್ಕ್ರೀನ್\u200cಶಾಟ್\u200cಗಳನ್ನು ಕಳುಹಿಸಿ.',
    },
    'Days you earned on each app since {day} (gig-worker social security counts these):': {
        "Hindi": '{day} से हर ऐप पर जिन दिनों आपकी कमाई हुई (गिग वर्कर सामाजिक सुरक्षा में ये दिन गिने जाते हैं):',
        "Bengali": '{day} থেকে প্রতিটা অ্যাপে যেসব দিন আয় হয়েছে (গিগ কর্মীদের সামাজিক সুরক্ষায় এই দিনগুলো গোনা হয়):',
        "Kannada": '{day} ರಿಂದ ಪ್ರತಿ ಆ್ಯಪ್\u200cನಲ್ಲಿ ನೀವು ಗಳಿಸಿದ ದಿನಗಳು (ಗಿಗ್ ಕಾರ್ಮಿಕರ ಸಾಮಾಜಿಕ ಭದ್ರತೆಗೆ ಈ ದಿನಗಳನ್ನು ಎಣಿಸಲಾಗುತ್ತದೆ):',
    },
    '{platform}: {n} of {need} days': {
        "Hindi": '{platform}: {need} में से {n} दिन',
        "Bengali": '{platform}: {need} দিনের মধ্যে {n} দিন',
        "Kannada": '{platform}: {need} ರಲ್ಲಿ {n} ದಿನಗಳು',
    },
    'All apps together: {n} of {need} days': {
        "Hindi": 'सभी ऐप मिलाकर: {need} में से {n} दिन',
        "Bengali": 'সব অ্যাপ মিলিয়ে: {need} দিনের মধ্যে {n} দিন',
        "Kannada": 'ಎಲ್ಲಾ ಆ್ಯಪ್\u200cಗಳು ಸೇರಿ: {need} ರಲ್ಲಿ {n} ದಿನಗಳು',
    },
    "That's enough days for the gig-worker social security schemes this year.": {
        "Hindi": 'इस साल गिग वर्कर सामाजिक सुरक्षा योजनाओं के लिए इतने दिन काफ़ी हैं।',
        "Bengali": 'এ বছর গিগ কর্মীদের সামাজিক সুরক্ষা প্রকল্পের জন্য এই দিনগুলো যথেষ্ট।',
        "Kannada": 'ಈ ವರ್ಷ ಗಿಗ್ ಕಾರ್ಮಿಕರ ಸಾಮಾಜಿಕ ಭದ್ರತಾ ಯೋಜನೆಗಳಿಗೆ ಇಷ್ಟು ದಿನಗಳು ಸಾಕು.',
    },
    "I only count days you logged trips or sent order screenshots for, so your app's own count may be higher.": {
        "Hindi": 'मैं सिर्फ़ वही दिन गिनता हूँ जिनकी ट्रिप आपने लॉग की या ऑर्डर के स्क्रीनशॉट भेजे, इसलिए ऐप की अपनी गिनती ज़्यादा हो सकती है।',
        "Bengali": 'আমি শুধু সেই দিনগুলো গুনি যেদিনের ট্রিপ আপনি লগ করেছেন বা অর্ডারের স্ক্রিনশট পাঠিয়েছেন, তাই অ্যাপের নিজের হিসাবে দিন বেশি হতে পারে।',
        "Kannada": 'ನೀವು ಟ್ರಿಪ್ ದಾಖಲಿಸಿದ ಅಥವಾ ಆರ್ಡರ್ ಸ್ಕ್ರೀನ್\u200cಶಾಟ್ ಕಳುಹಿಸಿದ ದಿನಗಳನ್ನು ಮಾತ್ರ ನಾನು ಎಣಿಸುತ್ತೇನೆ, ಹಾಗಾಗಿ ಆ್ಯಪ್\u200cನ ಸ್ವಂತ ಎಣಿಕೆ ಹೆಚ್ಚಿರಬಹುದು.',
    },
    "Note": {"Hindi": "ध्यान दें", "Bengali": "খেয়াল রাখুন", "Kannada": "ಗಮನಿಸಿ"},
}


def display_name(language: str) -> str:
    """How a language is named in a reply written in that same language."""
    return NATIVE[language] if language in TRANSLATED else language


def tr(language: str, english: str, /, **values) -> str:
    """`english` in the worker's language, with the values filled in. Falls back to English."""
    text = CATALOG.get(english, {}).get(language, english)
    return text.format(**values) if values else text


def day(d: date, language: str, weekday: bool = False, year: bool = False) -> str:
    """'Mon 29 Sep' / 'सोमवार 29 सितंबर'. Digits stay Western: that's what the apps show."""
    if language not in MONTHS:
        text = (f"{d:%a} " if weekday else "") + f"{d.day} {d:%b}"
    else:
        text = (f"{WEEKDAYS[language].split()[d.weekday()]} " if weekday else "") \
               + f"{d.day} {MONTHS[language].split()[d.month - 1]}"
    return text + (f" {d.year}" if year else "")


def script_language(text: str) -> str | None:
    """The language whose script most of the letters are in, or None for Latin/none."""
    counts = {lang: sum(lo <= ord(c) <= hi for c in text) for lang, (lo, hi) in SCRIPTS.items()}
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    latin = sum(c.isascii() and c.isalpha() for c in text)
    return lang if n and n >= latin else None


_SPOKEN_AMOUNT = re.compile(r"₹\s?(\d[\d,]*(?:\.\d+)?)")


def for_speech(text: str, language: str) -> str:
    """Text a TTS voice reads well: no bullets or emoji, '₹1,250' → '1250 रुपये'."""
    word = RUPEES.get(language, RUPEES["English"])
    text = _SPOKEN_AMOUNT.sub(lambda m: f"{m.group(1).replace(',', '')} {word}", text)
    text = re.sub(r"[•⚠🎤“”]", "", text)
    return re.sub(r"[ \t]+", " ", text).strip()
