/* Lightweight UI translation (Telugu, Hindi). Exact-match on visible text
   nodes + placeholders, so templates need no markup changes. English is the
   source of truth; unknown strings simply stay in English.
   NOTE: translations should be reviewed by a native speaker before launch. */
(function () {
  "use strict";
  var D = {
    te: {
      "Home": "హోమ్", "Impact": "ప్రభావం", "Raise a Complaint": "ఫిర్యాదు చేయండి", "Emergency Contacts": "అత్యవసర సంప్రదింపులు",
      "Acts & Laws": "చట్టాలు", "User Login": "యూజర్ లాగిన్", "Admin Login": "అడ్మిన్ లాగిన్", "Log out": "లాగ్ అవుట్",
      "Search": "శోధన", "Overview": "అవలోకనం", "Records": "రికార్డులు", "Reference": "సూచన", "Response": "స్పందన", "System": "వ్యవస్థ", "You": "మీరు",
      "Risk & analytics": "ప్రమాద విశ్లేషణ", "Dashboard": "డాష్‌బోర్డ్", "Users Management": "వినియోగదారుల నిర్వహణ", "Child Records": "పిల్లల రికార్డులు",
      "Child Data": "పిల్లల డేటా", "Family Records": "కుటుంబ రికార్డులు", "Family Data": "కుటుంబ డేటా", "Dataset Management": "డేటాసెట్ నిర్వహణ", "Data Upload": "డేటా అప్‌లోడ్",
      "Risk Predictions": "ప్రమాద అంచనాలు", "Risk Prediction": "ప్రమాద అంచనా", "Risk Results": "ప్రమాద ఫలితాలు", "Analytics": "విశ్లేషణలు",
      "Risk Heatmap": "ప్రమాద హీట్‌మ్యాప్", "Map / Heatmap": "మ్యాప్ / హీట్‌మ్యాప్", "Complaints Management": "ఫిర్యాదుల నిర్వహణ", "Complaints": "ఫిర్యాదులు",
      "Schemes": "పథకాలు", "Alerts": "హెచ్చరికలు", "Reports": "నివేదికలు", "Model Management": "మోడల్ నిర్వహణ", "Activity Logs": "కార్యకలాప లాగ్‌లు",
      "System Settings": "సిస్టమ్ సెట్టింగ్‌లు", "Cases": "కేసులు", "Messages": "సందేశాలు", "Profile": "ప్రొఫైల్", "Complaint Queue": "ఫిర్యాదుల క్యూ",
      "Risk analytics dashboard": "ప్రమాద విశ్లేషణ డాష్‌బోర్డ్", "Total children": "మొత్తం పిల్లలు", "Low risk": "తక్కువ ప్రమాదం", "Medium risk": "మధ్యస్థ ప్రమాదం",
      "High risk": "అధిక ప్రమాదం", "Critical risk": "తీవ్ర ప్రమాదం", "Model accuracy": "మోడల్ ఖచ్చితత్వం", "Open alerts": "తెరిచిన హెచ్చరికలు", "Open cases": "తెరిచిన కేసులు",
      "New complaints": "కొత్త ఫిర్యాదులు", "Pending accounts": "పెండింగ్ ఖాతాలు", "Live activity": "ప్రత్యక్ష కార్యకలాపం", "Risk band distribution": "ప్రమాద వర్గాల పంపిణీ",
      "District risk ranking": "జిల్లా ప్రమాద ర్యాంకింగ్", "Village risk ranking": "గ్రామ ప్రమాద ర్యాంకింగ్", "Children registered over time": "కాలక్రమేణా నమోదైన పిల్లలు",
      "Age distribution": "వయస్సు పంపిణీ", "Case pipeline": "కేసుల దశలు", "Complaint pipeline": "ఫిర్యాదుల దశలు", "Area-wise average risk": "ప్రాంతాల వారీ సగటు ప్రమాదం",
      "Risk-factor analysis": "ప్రమాద కారకాల విశ్లేషణ", "School attendance vs risk": "పాఠశాల హాజరు vs ప్రమాదం", "Age group × risk band": "వయస్సు గ్రూప్ × ప్రమాద వర్గం",
      "Alerts by severity": "తీవ్రత ప్రకారం హెచ్చరికలు", "Income vs risk": "ఆదాయం vs ప్రమాదం", "Risk trend": "ప్రమాద ధోరణి", "Platform activity": "ప్లాట్‌ఫారమ్ కార్యకలాపం",
      "Risk drivers & patterns": "ప్రమాద కారణాలు & నమూనాలు", "Deeper analysis": "లోతైన విశ్లేషణ", "What drives the risk score": "ప్రమాద స్కోరును ఏది నడిపిస్తుంది",
      "Data science for child protection": "బాలల రక్షణ కోసం డేటా సైన్స్", "See the impact data": "ప్రభావ డేటాను చూడండి", "Real children. Real workplaces.": "నిజమైన పిల్లలు. నిజమైన పని ప్రదేశాలు.",
      "Behind the numbers": "సంఖ్యల వెనుక", "My tasks": "నా పనులు", "System health": "సిస్టమ్ ఆరోగ్యం", "District": "జిల్లా", "Period": "కాలవ్యవధి", "All districts": "అన్ని జిల్లాలు",
      "Export CSV": "CSV ఎగుమతి", "Columns": "నిలువు వరుసలు", "Views": "వీక్షణలు", "Heatmap": "హీట్‌మ్యాప్", "Clusters": "క్లస్టర్లు", "Points": "పాయింట్లు",
      "What-if simulator": "ఏమైతే సిమ్యులేటర్", "Reset": "రీసెట్", "Language": "భాష", "Low": "తక్కువ", "Medium": "మధ్యస్థ", "High": "అధిక", "Critical": "తీవ్ర"
    },
    hi: {
      "Home": "होम", "Impact": "प्रभाव", "Raise a Complaint": "शिकायत दर्ज करें", "Emergency Contacts": "आपातकालीन संपर्क",
      "Acts & Laws": "अधिनियम और कानून", "User Login": "यूज़र लॉगिन", "Admin Login": "एडमिन लॉगिन", "Log out": "लॉग आउट",
      "Search": "खोज", "Overview": "सारांश", "Records": "रिकॉर्ड", "Reference": "संदर्भ", "Response": "कार्रवाई", "System": "प्रणाली", "You": "आप",
      "Risk & analytics": "जोखिम और विश्लेषण", "Dashboard": "डैशबोर्ड", "Users Management": "उपयोगकर्ता प्रबंधन", "Child Records": "बच्चों के रिकॉर्ड",
      "Child Data": "बच्चों का डेटा", "Family Records": "परिवार रिकॉर्ड", "Family Data": "परिवार डेटा", "Dataset Management": "डेटासेट प्रबंधन", "Data Upload": "डेटा अपलोड",
      "Risk Predictions": "जोखिम पूर्वानुमान", "Risk Prediction": "जोखिम पूर्वानुमान", "Risk Results": "जोखिम परिणाम", "Analytics": "विश्लेषण",
      "Risk Heatmap": "जोखिम हीटमैप", "Map / Heatmap": "मानचित्र / हीटमैप", "Complaints Management": "शिकायत प्रबंधन", "Complaints": "शिकायतें",
      "Schemes": "योजनाएँ", "Alerts": "चेतावनियाँ", "Reports": "रिपोर्ट", "Model Management": "मॉडल प्रबंधन", "Activity Logs": "गतिविधि लॉग",
      "System Settings": "सिस्टम सेटिंग्स", "Cases": "मामले", "Messages": "संदेश", "Profile": "प्रोफ़ाइल", "Complaint Queue": "शिकायत कतार",
      "Risk analytics dashboard": "जोखिम विश्लेषण डैशबोर्ड", "Total children": "कुल बच्चे", "Low risk": "कम जोखिम", "Medium risk": "मध्यम जोखिम",
      "High risk": "उच्च जोखिम", "Critical risk": "गंभीर जोखिम", "Model accuracy": "मॉडल सटीकता", "Open alerts": "खुली चेतावनियाँ", "Open cases": "खुले मामले",
      "New complaints": "नई शिकायतें", "Pending accounts": "लंबित खाते", "Live activity": "लाइव गतिविधि", "Risk band distribution": "जोखिम श्रेणी वितरण",
      "District risk ranking": "जिला जोखिम रैंकिंग", "Village risk ranking": "गाँव जोखिम रैंकिंग", "Children registered over time": "समय के साथ पंजीकृत बच्चे",
      "Age distribution": "आयु वितरण", "Case pipeline": "मामलों के चरण", "Complaint pipeline": "शिकायतों के चरण", "Area-wise average risk": "क्षेत्रवार औसत जोखिम",
      "Risk-factor analysis": "जोखिम कारक विश्लेषण", "School attendance vs risk": "स्कूल उपस्थिति बनाम जोखिम", "Age group × risk band": "आयु वर्ग × जोखिम श्रेणी",
      "Alerts by severity": "गंभीरता के अनुसार चेतावनियाँ", "Income vs risk": "आय बनाम जोखिम", "Risk trend": "जोखिम रुझान", "Platform activity": "प्लेटफ़ॉर्म गतिविधि",
      "Risk drivers & patterns": "जोखिम कारक और पैटर्न", "Deeper analysis": "गहन विश्लेषण", "What drives the risk score": "जोखिम स्कोर किससे तय होता है",
      "Data science for child protection": "बाल संरक्षण के लिए डेटा साइंस", "See the impact data": "प्रभाव डेटा देखें", "Real children. Real workplaces.": "असली बच्चे। असली कार्यस्थल।",
      "Behind the numbers": "आँकड़ों के पीछे", "My tasks": "मेरे कार्य", "System health": "सिस्टम स्थिति", "District": "जिला", "Period": "अवधि", "All districts": "सभी जिले",
      "Export CSV": "CSV निर्यात", "Columns": "कॉलम", "Views": "दृश्य", "Heatmap": "हीटमैप", "Clusters": "क्लस्टर", "Points": "बिंदु",
      "What-if simulator": "क्या-अगर सिम्युलेटर", "Reset": "रीसेट", "Language": "भाषा", "Low": "कम", "Medium": "मध्यम", "High": "उच्च", "Critical": "गंभीर"
    }
  };
  var PH = {
    te: { "Search": "శోధించండి" }, hi: { "Search": "खोजें" }
  };

  function walk(lang) {
    var map = D[lang] || null;
    var w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
      acceptNode: function (n) {
        var p = n.parentNode;
        if (!p || /^(SCRIPT|STYLE|TEXTAREA|OPTION|NOSCRIPT)$/.test(p.nodeName)) return NodeFilter.FILTER_REJECT;
        if (p.closest && p.closest("[data-i18n-skip],canvas,.palette")) return NodeFilter.FILTER_REJECT;
        return n.nodeValue.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      }
    });
    var n;
    while ((n = w.nextNode())) {
      if (n.__en === undefined) n.__en = n.nodeValue;
      var key = n.__en.trim().replace(/&amp;/g, "&");
      var out = map && map[key];
      if (out) { var m = n.__en.match(/^(\s*)[\s\S]*?(\s*)$/); n.nodeValue = m[1] + out + m[2]; }
      else if (n.nodeValue !== n.__en) n.nodeValue = n.__en;
    }
    Array.prototype.forEach.call(document.querySelectorAll("[placeholder]"), function (el) {
      if (el.__enph === undefined) el.__enph = el.getAttribute("placeholder");
      var t = PH[lang] && PH[lang][el.__enph];
      el.setAttribute("placeholder", t || el.__enph);
    });
  }

  window.CLRI_I18N = { apply: walk };
  var lang = null; try { lang = localStorage.getItem("clri-lang"); } catch (e) {}
  if (lang && lang !== "en") { if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { walk(lang); }); else walk(lang); }
})();
