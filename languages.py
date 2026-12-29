"""The languages an answer can be translated to: code, English name, its own name.
In alphabetical order of the English names, as Settings lists them."""
ALL = [line.split('|') for line in '''
sq|Albanian|Shqip
ar|Arabic|العربية
hy|Armenian|Հայերեն
az|Azerbaijani|Azərbaycanca
eu|Basque|Euskara
be|Belarusian|Беларуская
bn|Bengali|বাংলা
bs|Bosnian|Bosanski
bg|Bulgarian|Български
ca|Catalan|Català
zh|Chinese (Simplified)|简体中文
zh-tw|Chinese (Traditional)|繁體中文
hr|Croatian|Hrvatski
cs|Czech|Čeština
da|Danish|Dansk
nl|Dutch|Nederlands
en|English|English
et|Estonian|Eesti
fil|Filipino|Filipino
fi|Finnish|Suomi
fr|French|Français
gl|Galician|Galego
ka|Georgian|ქართული
de|German|Deutsch
el|Greek|Ελληνικά
gu|Gujarati|ગુજરાતી
he|Hebrew|עברית
hi|Hindi|हिन्दी
hu|Hungarian|Magyar
is|Icelandic|Íslenska
id|Indonesian|Bahasa Indonesia
ga|Irish|Gaeilge
it|Italian|Italiano
ja|Japanese|日本語
kn|Kannada|ಕನ್ನಡ
kk|Kazakh|Қазақша
km|Khmer|ខ្មែរ
ko|Korean|한국어
lv|Latvian|Latviešu
lt|Lithuanian|Lietuvių
mk|Macedonian|Македонски
ms|Malay|Bahasa Melayu
ml|Malayalam|മലയാളം
mr|Marathi|मराठी
mn|Mongolian|Монгол
ne|Nepali|नेपाली
nb|Norwegian|Norsk
fa|Persian|فارسی
pl|Polish|Polski
pt-br|Portuguese (Brazil)|Português (Brasil)
pt|Portuguese (Portugal)|Português (Portugal)
pa|Punjabi|ਪੰਜਾਬੀ
ro|Romanian|Română
ru|Russian|Русский
sr|Serbian|Српски
si|Sinhala|සිංහල
sk|Slovak|Slovenčina
sl|Slovenian|Slovenščina
es|Spanish|Español
sw|Swahili|Kiswahili
sv|Swedish|Svenska
ta|Tamil|தமிழ்
te|Telugu|తెలుగు
th|Thai|ไทย
tr|Turkish|Türkçe
uk|Ukrainian|Українська
ur|Urdu|اردو
uz|Uzbek|Oʻzbekcha
vi|Vietnamese|Tiếng Việt
cy|Welsh|Cymraeg
'''.strip().split('\n')]
RIGHT_TO_LEFT = {'ar', 'fa', 'he', 'ur'}
NAMES = {code: name + (', written right to left' if code in RIGHT_TO_LEFT else '') for code, name, _ in ALL}
