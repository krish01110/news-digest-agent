// English and Hindi. Page text is looked up in HINDI by its English wording; news text (points,
// headlines, answers) is translated by the gateway and remembered in `translations`.

const HINDI = {
  "Get digest": "डाइजेस्ट बनाएँ",
  "Topic": "विषय",
  "Dark mode": "डार्क मोड",
  "Checking services": "सेवाओं की जाँच हो रही है",
  "Gateway unreachable": "गेटवे से संपर्क नहीं",
  "All {n} services up": "सभी {n} सेवाएँ चालू",
  "{down} of {n} services down": "{n} में से {down} सेवाएँ बंद",
  "up": "चालू",
  "down": "बंद",
  "Five points on today’s news, each with its source": "आज की ख़बर पाँच बिंदुओं में, हर बिंदु स्रोत के साथ",
  "A topic, like electric vehicles": "कोई विषय, जैसे इलेक्ट्रिक वाहन",
  "Trending now": "अभी चर्चा में",
  "Topics to try": "ये विषय आज़माएँ",
  "Your recent digests": "आपके हाल के डाइजेस्ट",
  "Show points by mood": "रुख़ के अनुसार बिंदु देखें",
  "Written from headlines only. Retrieval was unavailable for this run, so no point cites a source":
    "केवल शीर्षकों से लिखा गया। इस बार लेख नहीं खोजे जा सके, इसलिए किसी बिंदु के साथ स्रोत नहीं है",
  "Couldn’t translate this digest, so it is shown in English": "इस डाइजेस्ट का अनुवाद नहीं हो सका, इसलिए यह अंग्रेज़ी में है",
  "Machine translated": "मशीनी अनुवाद",
  "Ask about these articles": "इन लेखों के बारे में पूछें",
  "Question about these articles": "इन लेखों के बारे में सवाल",
  "e.g. What is holding back adoption?": "जैसे, इसे अपनाने में रुकावट क्या है?",
  "Ask": "पूछें",
  "Built with FastAPI, LangChain, Qdrant, Redis and Docker": "FastAPI, LangChain, Qdrant, Redis और Docker से बना",
  "Live system": "लाइव सिस्टम",
  "Source on GitHub": "GitHub पर कोड",
  "Close": "बंद करें",
  "Service map": "सेवाओं का नक्शा",

  "Read the headlines": "शीर्षक पढ़ना",
  "Reading live feeds": "ताज़ा फ़ीड पढ़ी जा रही है",
  "Retrieve passages": "अंश खोजना",
  "Reading and searching the articles": "लेख पढ़े और खोजे जा रहे हैं",
  "Write five points": "पाँच बिंदु लिखना",
  "Writing from the passages": "अंशों से लिखा जा रहा है",
  "Mark the mood": "रुख़ पहचानना",
  "Judging each point": "हर बिंदु का रुख़ परखा जा रहा है",
  "Translating into Hindi": "हिन्दी में अनुवाद हो रहा है",
  "Routes, limits, caches": "अनुरोध भेजता और सँभालता है",
  "Remembers recent digests": "हाल के डाइजेस्ट याद रखता है",
  "Decides which tool to call": "अगला टूल चुनता है",
  "The language model": "भाषा मॉडल",
  "Reads live feeds": "ताज़ा फ़ीड पढ़ता है",
  "Searches article text in Qdrant": "Qdrant में लेख खोजता है",
  "Writes cited points": "स्रोत सहित बिंदु लिखता है",
  "Marks the mood": "रुख़ पहचानता है",
  "Live run": "लाइव रन",
  "Each light is an event from the agent": "हर रोशनी एजेंट का एक क़दम है",
  "Streaming this run": "यह रन दिखा रहा है",
  "Choosing the next tool": "अगला टूल चुन रहा है",
  "The agent is choosing its next tool": "एजेंट अगला टूल चुन रहा है",
  "Thinking": "सोच रहा है",
  "Fallback is finishing the run": "फ़ॉलबैक रन पूरा कर रहा है",
  "Waiting for the tool": "टूल का इंतज़ार",
  "How this digest was made": "यह डाइजेस्ट कैसे बना",
  "Every step chosen by the agent": "हर क़दम एजेंट ने चुना",
  "{n} of {steps} run by the fallback": "{steps} में से {n} फ़ॉलबैक ने चलाए",
  "run by the fallback": "फ़ॉलबैक ने चलाया",
  "chosen by the agent": "एजेंट ने चुना",
  "Answered from the cache": "कैश से जवाब दिया",
  "Streamed the run": "रन दिखाया",
  "Had this digest": "यह डाइजेस्ट मौजूद था",
  "Served from the cache": "कैश से मिला",
  "Served from the cache, first made in {time}": "कैश से मिला, पहली बार {time} में बना",
  "Unavailable, headlines only": "उपलब्ध नहीं, केवल शीर्षक",
  "Done": "पूरा",

  "1 headline": "1 शीर्षक", "{n} headlines": "{n} शीर्षक",
  "1 passage": "1 अंश", "{n} passages": "{n} अंश",
  "1 article": "1 लेख", "{n} articles": "{n} लेख",
  "1 point": "1 बिंदु", "{n} points": "{n} बिंदु",
  "1 step": "1 क़दम", "{n} steps": "{n} क़दम",
  "1 tool call": "1 टूल कॉल", "{n} tool calls": "{n} टूल कॉल",
  "{headlines} from the live feeds": "ताज़ा फ़ीड से {headlines}",
  "{passages} kept, from {articles}": "{articles} से {passages} चुने गए",
  "The {headlines} it read": "पढ़े गए {headlines}",
  "{headlines} read": "{headlines} पढ़े",
  "from cache in {n} ms": "कैश से {n} ms में",

  "Positive": "सकारात्मक",
  "Neutral": "तटस्थ",
  "Negative": "नकारात्मक",
  "Mood to come": "रुख़ अभी तय होगा",
  "Overall positive": "कुल मिलाकर सकारात्मक",
  "Overall neutral": "कुल मिलाकर तटस्थ",
  "Overall negative": "कुल मिलाकर नकारात्मक",
  "All {n}": "सभी {n}",
  "Mood of the points: {positive} positive, {neutral} neutral, {negative} negative":
    "बिंदुओं का रुख़: {positive} सकारात्मक, {neutral} तटस्थ, {negative} नकारात्मक",
  "Source {n}": "स्रोत {n}",
  "Full article": "पूरा लेख",
  "Feed snippet": "फ़ीड का अंश",
  "similarity {n}": "समानता {n}",
  "Unknown source": "अज्ञात स्रोत",
  "Open the article": "लेख खोलें",
  "Show passage": "मूल अंश देखें",
  "Hide passage": "मूल अंश छिपाएँ",
  "No source cited": "कोई स्रोत नहीं दिया",
  "No source retrieved": "कोई स्रोत नहीं मिला",
  "Also retrieved, not cited by any point": "ये अंश भी मिले, पर किसी बिंदु में नहीं आए",
  "More on “{phrase}”": "“{phrase}” पर और जानें",
  "Searching the indexed articles": "लेखों में खोज हो रही है",

  "Try again": "फिर कोशिश करें",
  "Choose another topic": "दूसरा विषय चुनें",
  "No digest for this topic": "इस विषय पर डाइजेस्ट नहीं बना",
  "No recent news found.": "इस विषय पर हाल की कोई ख़बर नहीं मिली।",
  "Can't reach the gateway": "गेटवे से संपर्क नहीं हो पाया",
  "Can't reach the gateway.": "गेटवे से संपर्क नहीं हो पाया।",
  "Check that the project is running (docker compose up).": "देखें कि प्रोजेक्ट चल रहा है (docker compose up)।",
  "Too many requests": "बहुत ज़्यादा अनुरोध",
  "The model is busy": "मॉडल अभी व्यस्त है",
  "Something went wrong": "कुछ गड़बड़ हो गई",
  "The topic must be 2 to 100 characters.": "विषय 2 से 100 अक्षरों का होना चाहिए।",
  "The connection closed before the digest was done.": "डाइजेस्ट पूरा होने से पहले कनेक्शन टूट गया।",
};

let language = document.documentElement.lang === "hi" ? "hi" : "en"; // set in <head>, before the first paint

function t(text, values = {}) {
  const found = (language === "hi" && HINDI[text]) || String(text ?? "");
  return found.replace(/\{(\w+)\}/g, (gap, name) => values[name] ?? gap);
}

const plural = (n, word) => t(n === 1 ? `1 ${word}` : `{n} ${word}s`, { n });

/* ---------- News text ---------- */

const translations = new Map(); // English news text -> Hindi

const news = (text) => (language === "hi" && translations.get(text)) || String(text ?? "");

// Some headlines, and answers to questions asked in Hindi, are in Hindi already.
function needsHindi(text) {
  const letters = (pattern) => (text.match(pattern) || []).length;
  return !translations.has(text) && letters(/[a-z]/gi) > letters(/[\u0900-\u097f]/g);
}

async function requestHindi(texts) {
  const res = await fetch("/api/translate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ texts, language: "hi" }),
    signal: AbortSignal.timeout(45000),
  });
  if (!res.ok) throw new Error(`translate: HTTP ${res.status}`);
  (await res.json()).texts.forEach((text, i) => { if (text) translations.set(texts[i], text); });
}

// Fetch the Hindi for these texts, with one more try because a busy model usually recovers in seconds.
// A text that could not be translated stays in English, and the page says so beside the digest.
async function loadTranslations(texts) {
  const missing = [...new Set(texts)].filter(needsHindi);
  for (let i = 0; i < missing.length; i += 40) {
    const batch = missing.slice(i, i + 40);
    try {
      await requestHindi(batch).catch(async (err) => {
        if (err.name === "TimeoutError") throw err;
        await new Promise((resolve) => { setTimeout(resolve, 4000); });
        await requestHindi(batch);
      });
    } catch (err) {
      console.warn(err);
    }
  }
}

/* ---------- Text written in index.html ---------- */

const originals = new Map(); // element -> its English text and attributes

function translatePage() {
  document.documentElement.lang = language;
  document.querySelectorAll("[data-t]").forEach((el) => {
    if (!originals.has(el)) originals.set(el, el.textContent);
    el.textContent = t(originals.get(el));
  });
  document.querySelectorAll("[data-t-attr]").forEach((el) => {
    if (!el.english) el.english = Object.fromEntries(el.dataset.tAttr.split(" ").map((name) => [name, el.getAttribute(name)]));
    Object.entries(el.english).forEach(([name, text]) => el.setAttribute(name, t(text)));
  });
}
