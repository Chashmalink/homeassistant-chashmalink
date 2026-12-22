<div dir="rtl">

# חשמלינק ל-Home Assistant

כמה עולה לכם החשמל באמת, לפי המסלול שלכם, ישירות ב-Home Assistant.

- **המחיר עכשיו**, אחרי ההנחה של המסלול, וגם 48 השעות הבאות.
- **מתי ההנחה פעילה**, לאוטומציות כמו הפעלת מכונת הכביסה בלילה.
- **עלות לכל שעה** בלוח האנרגיה, גם כשהנתונים מגיעים ממונה חברת החשמל.
- **עלות וחיסכון החודש.**
- **המסלול הזול ביותר** לפי הצריכה שלכם. רק אם תאשרו.
- **צריכה טיפוסית** בעיר שלכם ובארץ.

בלי חשבון, בלי מפתח ובלי תשלום.

## התקנה

דרושה גרסה 2026.10 ומעלה של Home Assistant.

1. ב-HACS (או ב-Marketplace): שלוש הנקודות > **Custom repositories**.
2. מוסיפים את `https://github.com/Chashmalink/homeassistant-chashmalink` מסוג **Integration**, ומתקינים את חשמלינק.
3. מפעילים מחדש את Home Assistant.
4. **הגדרות > מכשירים ושירותים > הוספת אינטגרציה > Chashmalink**.
5. בוחרים ספק ומסלול. אפשר גם לבחור את המונה ואת העיר.

כדי לקבל את הצריכה ממונה חכם של חברת החשמל, התקינו קודם את [אינטגרציית IEC](https://github.com/GuyKh/iec-custom-component). זה פרויקט נפרד שאינו שלנו. אפשר גם לבחור כל חיישן אנרגיה שמודד את כל הבית.

## עלות בלוח האנרגיה

1. **הגדרות > לוחות מחוונים > אנרגיה**, ועורכים את הצריכה מהרשת.
2. בוחרים **Use an entity tracking the total costs**.
3. בוחרים את הנתון של חשמלינק ששמו מסתיים ב-`cost`.

העלות מחושבת מהתאריך שבו אמרתם שהמסלול התחיל. נתוני חברת החשמל מגיעים באיחור של עד יומיים, והעלות מתעדכנת איתם.

## החלפתם מסלול?

בהגדרות האינטגרציה בוחרים **מסלול או ספק** ואת התאריך שבו המסלול החדש התחיל. העלויות מלפני התאריך נשארות לפי המסלול הקודם.

## תבניות לאוטומציות

- [הודעה כשההנחה מתחילה](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FChashmalink%2Fhomeassistant-chashmalink%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fchashmalink%2Fnotify_discount_start.yaml)
- [הפעלת מכשיר בשעות ההנחה](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FChashmalink%2Fhomeassistant-chashmalink%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fchashmalink%2Frun_in_discount.yaml)

## מה נשלח אלינו

המחיר והעלות מחושבים אצלכם. האינטגרציה מורידה מחשמלינק את רשימת המסלולים ואת נתוני הערים, ולא שולחת איזו עיר בחרתם.

רק אם תאשרו **השוואת מסלולים**, נשלחים סיכום הצריכה לפי יום בשבוע ושעה, מספר השעות שנמדדו, המסלול הנוכחי ואחוז ההנחה אם הזנתם אחר. לא נשלחים שם, כתובת או מספר מונה. הנתונים משמשים רק לחישוב התשובה ולא נשמרים. אפשר לבטל בכל רגע בהגדרות. [מדיניות הפרטיות](https://www.chashmalink.com/privacy)

## כדאי לדעת

- **החשבון יהיה גבוה יותר.** מחושב רק החשמל עצמו, כולל מע"מ. תשלומים קבועים לא כלולים.
- **ההשוואה דורשת 14 ימי נתונים לפחות.** פחות משנה של נתונים משקפת את העונה שבה נמדדו.
- **תנאי המסלול נשמרים ביום שבחרתם אותו.** אם הספק משנה תנאים ללקוחות חדשים תקבלו הודעה, והמחיר שלכם לא משתנה לבד.
- **הנחה שיורדת אחרי שנה** לא מתעדכנת לבד. בחרו שוב את המסלול עם האחוז החדש.
- **תקרת הנחה שנתית** לא נכללת בחישוב העלות.
- **מסלול שההנחה בו תלויה בגובה החשבון** לא מופיע ברשימה, כי אין לו מחיר לשעה.

חשמלינק מקבלת עמלה מחלק מהספקים כשלקוח עובר דרכה. העמלה אינה משפיעה על הדירוג.

מצאתם טעות? [פתחו פנייה](https://github.com/Chashmalink/homeassistant-chashmalink/issues).

</div>

---

# Chashmalink for Home Assistant

What electricity really costs on your Israeli plan: the current price after your discount, hourly cost for the Energy dashboard (including IEC smart meter data), whether the discount is on now, and, if you agree, the cheapest plan for your usage. No account and no key.

**Install:** add this repository to HACS as a custom **Integration**, restart, then add **Chashmalink** under Settings > Devices & services. Needs Home Assistant 2026.10 or later.

**Energy dashboard:** edit your grid consumption, choose "Use an entity tracking the total costs", and pick the Chashmalink statistic ending in `cost`.

**Privacy:** prices and costs are calculated on your system. Only if you turn on plan comparison, usage totals by weekday and hour, the hours measured, your plan and your own discount percentage (if you entered one) are sent. They are used for the answer and not stored.

**Limits:** energy only, VAT included, without fixed charges. Yearly discount caps and discounts that drop after the first year are not applied automatically.

Chashmalink earns a referral fee from some suppliers when a customer switches through it. It does not affect the ranking.

MIT licence.
