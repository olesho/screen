"""The languages an answer can be translated to: code, English name, its own name."""
ALL = [line.split('|') for line in '''
uk|Ukrainian|Українська
en|English|English
ar|Arabic|العربية
az|Azerbaijani|Azərbaycanca
be|Belarusian|Беларуская
bg|Bulgarian|Български
bn|Bengali|বাংলা
bs|Bosnian|Bosanski
ca|Catalan|Català
cs|Czech|Čeština
cy|Welsh|Cymraeg
da|Danish|Dansk
de|German|Deutsch
el|Greek|Ελληνικά
es|Spanish|Español
et|Estonian|Eesti
eu|Basque|Euskara
fa|Persian|فارسی
fi|Finnish|Suomi
fil|Filipino|Filipino
fr|French|Français
ga|Irish|Gaeilge
gl|Galician|Galego
gu|Gujarati|ગુજરાતી
he|Hebrew|עברית
hi|Hindi|हिन्दी
hr|Croatian|Hrvatski
hu|Hungarian|Magyar
hy|Armenian|Հայերեն
id|Indonesian|Bahasa Indonesia
is|Icelandic|Íslenska
it|Italian|Italiano
ja|Japanese|日本語
ka|Georgian|ქართული
kk|Kazakh|Қазақша
km|Khmer|ខ្មែរ
kn|Kannada|ಕನ್ನಡ
ko|Korean|한국어
lt|Lithuanian|Lietuvių
lv|Latvian|Latviešu
mk|Macedonian|Македонски
ml|Malayalam|മലയാളം
mn|Mongolian|Монгол
mr|Marathi|मराठी
ms|Malay|Bahasa Melayu
nb|Norwegian|Norsk
ne|Nepali|नेपाली
nl|Dutch|Nederlands
pa|Punjabi|ਪੰਜਾਬੀ
pl|Polish|Polski
pt|Portuguese (Portugal)|Português (Portugal)
pt-br|Portuguese (Brazil)|Português (Brasil)
ro|Romanian|Română
ru|Russian|Русский
si|Sinhala|සිංහල
sk|Slovak|Slovenčina
sl|Slovenian|Slovenščina
sq|Albanian|Shqip
sr|Serbian|Српски
sv|Swedish|Svenska
sw|Swahili|Kiswahili
ta|Tamil|தமிழ்
te|Telugu|తెలుగు
th|Thai|ไทย
tr|Turkish|Türkçe
ur|Urdu|اردو
uz|Uzbek|Oʻzbekcha
vi|Vietnamese|Tiếng Việt
zh|Chinese (Simplified)|简体中文
zh-tw|Chinese (Traditional)|繁體中文
'''.strip().split('\n')]
RIGHT_TO_LEFT = {'ar', 'fa', 'he', 'ur'}
NAMES = {code: name + (', written right to left' if code in RIGHT_TO_LEFT else '') for code, name, _ in ALL}
