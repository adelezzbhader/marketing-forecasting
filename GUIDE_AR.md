# دليل Forecast Studio — شرح الموقع والكود

هذا الملف يشرح **كل صفحة** و**كل زر/عنصر تحكم** في الموقع، ثم يشرح **أين يوجد الكود**: الفرونت إند، الباك إند، وكود تعلم الآلة (ML).

> ملاحظة: واجهة الموقع نفسها بالإنجليزية، لذلك ذُكر اسم الزر كما يظهر في الشاشة، بجانب شرحه بالعربي.

---

## 1. نظرة سريعة

الموقع عبارة عن تطبيق ويب كامل لتوقع الإيرادات/المبيعات اعتمادًا على خمسة ملفات بيانات:

| الملف | النوع | مطلوب؟ | وظيفته |
|---|---|---|---|
| `transactions.csv` | معاملات | **نعم** | المصدر الأساسي للإيراد والعدد والكمية |
| `campaigns.csv` | حملات | لا | قنوات وأهداف الحملات (للسياق فقط) |
| `products.csv` | منتجات | لا | الفئات والمنتجات (للفلاتر والسياق) |
| `customers.csv` | عملاء | لا | خصائص العملاء (لا تُصدَّر أبدًا) |
| `events.csv` | أحداث | لا | سلوك وتفاعلات (للسياق فقط) |

سير العمل ثلاث خطوات فقط:

```
Upload → Insights → Report (Train + Download)
```

كل شيء حقيقي: لا توجد توقعات وهمية ولا أرقام ثابتة. النماذج تُدرَّب فعليًا على بياناتك، والتقسيم الزمني دائمًا زمني (بدون خلط عشوائي).

### تشغيل الموقع

```bat
start.bat
```

أو:

```powershell
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.loop:selector_loop_factory
```

> على Windows يستخدم المشروع **SelectorEventLoop** بدل Proactor لتجنّب رسائل `WinError 64` التي قد تظهر في الطرفية عند إغلاق المتصفح لاتصال خامل. هذه الرسائل لا توقف السيرفر ولا تفشل التدريب، لكن هذا الخيار يجعل السجل نظيفًا.

ثم افتح: <http://127.0.0.1:8000>

- وثائق الـ API: <http://127.0.0.1:8000/docs>
- للتطوير مع Vite: `cd frontend` ثم `npm run dev` (يعمل على 5173 ويحوّل `/api` إلى 8000).

---

## 2. الهيكل العام (يظهر في كل الصفحات)

الملف المسؤول: `frontend/src/components/Layout.tsx`

### الشريط الجانبي (Sidebar)

| العنصر | ماذا يفعل |
|---|---|
| شعار **Forecast Studio** | مجرد هوية بصرية، غير قابل للنقر |
| خطوات 01–03 | تنقّل بين صفحات سير العمل |
| **Upload data** | صفحة رفع البيانات. متاحة دائمًا |
| **Insights** | صفحة المؤشرات والملخص. تفتح فقط بعد نجاح التحقق من البيانات (`ready`) |
| **Forecast report** | صفحة التدريب والتقرير والتنزيل. تفتح بعد بدء تدريب أو وجود نتيجة |
| الخطوات المقفلة | تظهر باهتة مع رسالة `Complete the previous step first` ولا تقبل النقر |
| **✓** | تظهر أمام الخطوات المكتملة |

> بعد نجاح التدريب يظهر التقرير تلقائيًا في صفحة Report، حتى لو حدّثت المتصفح؛ لأن التطبيق يتابع الوظيفة في الخلفية ويحفظ معرّف الجلسة والوظيفة محليًا.

### بطاقة الجلسة (أسفل الشريط الجانبي)

| العنصر | ماذا يفعل |
|---|---|
| **Active session** | يعرض معرّف الجلسة الحالية |
| شارة **Your data / Demo data** | توضح هل البيانات مرفوعة أم تجريبية |
| `5 / 5 datasets · quality 92/100` | عدد مجموعات البيانات وجودة البيانات |
| **Start over with new data** | يطلب تأكيدًا لحذف الجلسة والبدء من جديد |
| **Yes, reset** | يحذف الجلسة من السيرفر + يمسح الحالة المحلية + يعيدك إلى Upload |
| **Cancel** | يلغي التأكيد |
| **API documentation ↗** | يفتح `/docs` في تبويب جديد |

### الشريط العلوي (Topbar)

| العنصر | ماذا يعرض |
|---|---|
| `Step N of 3` | رقم الخطوة الحالية |
| أسماء مجموعات البيانات | مثل `Campaigns, Customers, Events, Products, Transactions` |
| **API online / API offline / Connecting…** | حالة الاتصال بالباك إند (فحص كل 15 ثانية) |
| `Latest run · WAPE 13.4%` | خطأ آخر تشغيل ناجح (كلما قلّ كان أفضل) |

---

## 3. صفحة Upload data

الملف: `frontend/src/pages/UploadPage.tsx`  
المسار: `/upload`

هدفها: رفع الملفات، اكتشاف نوع كل ملف تلقائيًا أو تصحيحه يدويًا، ثم التحقق من صحتها قبل المتابعة.

### 3.1 منطقة الرفع (Dropzone)

| الزر/العنصر | ماذا يفعل |
|---|---|
| المربع الكبير **Drop CSV or XLSX files here** | بالنقر يفتح نافذة اختيار الملفات |
| السحب والإفلات | يقبل حتى 5 ملفات، كل ملف حتى 300 MB، بصيغة `.csv` أو `.xlsx` |
| `×` بجانب كل ملف | يحذف الملف من قائمة الانتظار قبل الرفع |
| **Upload N files** | يرفع الملفات إلى `/api/upload`، ثم يفحصها ويبني الجلسة. يكون معطّلًا إذا لم توجد ملفات |
| **Use demo data** | يحمّل الملفات الخمسة المرفقة مع المشروع عبر `/api/demo`. مخصص للتجربة فقط ويظهر كـ Demo |
| **Start over** (أعلى الصفحة) | يحذف الجلسة الحالية ويعيد الصفحة فارغة |

### 3.2 قائمة الملفات والربط (Mapping)

بعد الرفع تظهر بطاقة **Uploaded files**:

| العنصر | ماذا يفعل |
|---|---|
| اسم الملف + الحجم + عدد الصفوف | معلومات الملف |
| شارة `NN% match` | ثقة الاكتشاف التلقائي |
| القائمة المنسدلة بجانب الملف | تحدد نوع الملف: Transactions / Events / Campaigns / Products / Customers / Not mapped |
| تغيير الاختيار | يستدعي `/api/sessions/{id}/mapping` ويعيد التحقق. النوع المستخدم مسبقًا يظهر كـ `(already mapped)` |
| `Not mapped — choose a dataset.` | تحذير أن الملف لن يُستخدم حتى يتم ربطه |

### 3.3 ملخص التحقق (Data check)

| العنصر | المعنى |
|---|---|
| **Quality** | درجة جودة من 100 |
| **Datasets** | كم مجموعة من الخمس موجودة |
| **Errors / Warnings** | أعداد المشكلات حسب الخطورة |
| شارة **Ready** | كل الشروط الأساسية مستوفاة |
| شارة **Needs attention** | يوجد خطأ يمنع التوقع |
| **Issues to review** | قائمة مفصلة بالمشكلات والتوصيات |
| شريط **Data is ready.** | يوضح هل يمكن الانتقال إلى المؤشرات أم لا |

### 3.4 شريط الإجراء السفلي

| الزر | ماذا يفعل |
|---|---|
| **Continue to insights →** | ينتقل إلى `/insights`. معطّل حتى تصبح البيانات جاهزة |

---

## 4. صفحة Insights

الملف: `frontend/src/pages/InsightsPage.tsx`  
المسار: `/insights`

هدفها: عرض مؤشرات بسيطة وملخص سريع للبيانات بلغة مفهومة لصاحب العمل، ثم اختيار الأفق وبدء التدريب. لا تعرض توقعات بعد.

### 4.1 بطاقات المؤشرات (KPIs)

| البطاقة | المعنى |
|---|---|
| **Total revenue** | إجمالي الإيراد (الاسترداد مستبعد) |
| **Transactions** | عدد المعاملات وعدد أيام التاريخ |
| **Average order** | متوسط الإيراد لكل معاملة |
| **Last 30 days** | نسبة التغير مقارنة بالثلاثين يومًا السابقة |
| **Data quality** | درجة الجودة وعدد الأيام النشطة |

### 4.2 مخطط Monthly revenue

رسم أعمدة للإيراد الشهري، مع ذكر أقوى شهر. يأتي من `GET /api/sessions/{id}/insights`.

### 4.3 القصة التجارية (Business story)

بطاقة بارزة تحتوي:

| العنصر | المعنى |
|---|---|
| **headline** | أهم رسالة واحدة لصاحب العمل، مثل «الإيراد ينمو — بزيادة 2.2% في آخر 30 يومًا» |
| **summary** | جملتان بالأرقام المهمة: الإجمالي، عدد المبيعات، الفترة، ومقارنة آخر 30 يومًا |
| **highlights** | بطاقات صغيرة: الإيراد الكلي، آخر 30 يومًا، متوسط البيع، أعلى فئة، وأقوى يوم |
| **watchouts** | مخاطر تستحق الانتباه (تراجع، استرداد مرتفع، تغطية أيام ضعيفة، تركّز فئة) |
| **recommendations** | خطوات عملية بسيطة مبنية على البيانات |

كل هذه الحقول تُبنى في `backend/app/insights.py` من البيانات نفسها، بدون أي نصوص ثابتة.

### 4.4 Top segments

شرائط نسب لأعلى فئات المنتجات وقنوات الحملات (إن كانت ملفاتها مرفوعة). تعتمد على `products.csv` و`campaigns.csv`.

### 4.5 Build the forecast

| العنصر | ماذا يفعل |
|---|---|
| **30 days / 60 days / 90 days** | أفق التوقع اليومي |
| **Train the best model and build the report →** | يستدعي `/api/forecast/train` بإعداد `models: ["auto"]`، يدرّب كل النماذج المتاحة ويختار الأفضل زمنيًا، ثم ينقلك إلى `/report` |

لا يوجد اختيار يدوي للنموذج: التطبيق يرسل دائمًا `models: ["auto"]` مع `use_auto_selection: true`، ويحوّل أي إعداد قديم محفوظ في المتصفح إلى هذا الوضع تلقائيًا. الإعداد المرسل ثابت عمليًا: هدف الإيراد، تكرار يومي، واستبعاد الاسترداد. التدريب والتقييم زمنيان دائمًا.

---

## 5. صفحة Forecast report

الملف: `frontend/src/pages/ReportPage.tsx`  
المسار: `/report`

هدفها: متابعة التدريب، ثم عرض تقرير مختصر مع التوقع والتنزيل.

### 5.1 أثناء التدريب

| العنصر | ماذا يعرض |
|---|---|
| **Training in progress** | الحالة، المرحلة، ونسبة التقدم |
| شريط التقدم | `Aggregating → Training models → Selecting → Cross-validating → Holdout test → Generating forecast → Complete` |
| **log-panel** | آخر رسائل السجل |
| ملاحظة الاستمرار | يمكنك مغادرة الصفحة والعودة؛ التقدم محفوظ على السيرفر |

### 5.2 عند الفشل

| الزر | ماذا يفعل |
|---|---|
| **Back to insights** | يعيدك لاختيار الأفق والمحاولة مرة أخرى |
| **Review data** | يعيدك لصفحة البيانات |

### 5.3 أعلى التقرير (Business summary)

| العنصر/الزر | ماذا يفعل |
|---|---|
| **Selected model** | اسم النموذج الأفضل من بين كل النماذج المدرَّبة |
| **Confidence** | مستوى الموثوقية (High / Medium / Low) |
| **headline + summary** | ملخص بلغة بسيطة: الإجمالي المتوقع، المتوسط اليومي، ونطاق التخطيط 80% |
| **highlights** | بطاقات صغيرة بنفس أسلوب صفحة Insights |
| **Download PDF** | ينزّل لوحة PDF ملوّنة من صفحتين |
| **Download Excel** | ينزّل ملف Excel منسّقًا مع رسوم بيانية أصلية |

### 5.4 بطاقات الإحصاء

| البطاقة | المعنى |
|---|---|
| **Forecast total** | مجموع التوقعات المستقبلية |
| **Average / period** | متوسط التوقع لكل فترة |
| **Validation error** | خطأ التحقق (أقل = أفضل) |
| **Holdout error** | خطأ على آخر جزء لم يُستخدم في الاختيار |
| **History** | عدد الفترات التاريخية ومداها |

### 5.5 Actuals and forecast

مخطط يعرض الفعلي التاريخي، خط التوقع المتقطع، ونطاقات 80% و95%. خط **Forecast starts** يوضح بداية المستقبل.

### 5.6 Highlights / What to watch / Recommended actions

- **Highlights**: أهم الأرقام (الإجمالي المتوقع، المتوسط، النموذج الأفضل، الموثوقية، مدى الفترات).
- **What to watch**: تحذيرات المخاطر، مثل خطأ النموذج المرتفع أو تراجع التوقع.
- **Recommended actions**: خطوات عملية، مثل خطة بمبلغ معين أو مراجعة الأسعار والمخزون.
- **Reliability**: ملخص الموثوقية وأسبابها، مع توضيح أن فترات الثقة تقديرات عدم يقين وليست حدًا مضمونًا.

### 5.7 How the models compared

جدول مختصر بأفضل 5 نماذج حسب خطأ التحقق، مع تمييز النموذج المختار. يوضح أن الاختيار تم بمقارنة حقيقية وليس بشكل ثابت.

### 5.8 Forecast table

أول 12 فترة: Forecast، 80% low/high، 95% low/high. الجدول الكامل موجود في ملف Excel.

### 5.9 Notes

أهم التحذيرات والقيود (تغيّر السوق، الحملات المستقبلية، الارتباط ليس سببية…).

### 5.10 شريط الإجراء السفلي

| الزر | ماذا يفعل |
|---|---|
| **Download PDF** | لوحة PDF ملوّنة من صفحتين: مؤشرات، قصة تجارية، مخطط التوقع، تفاصيل التوقعات، ومقارنة النماذج |
| **Download Excel** | ملف Excel منسّق: Dashboard بألوان وبطاقات ورسوم بيانية أصلية، إضافة إلى أوراق Forecast وModel Metrics وValidation وHistory وReport |
| **Train again** | يعود إلى `/insights` لاختيار أفق آخر |

> كل التنزيلات تأتي من نفس وظيفة التدريب عبر `/api/forecast/export/{job_id}/{kind}`، حيث `kind` هو `report_pdf` أو `forecast_excel` في الواجهة. الباك إند ما زال يدعم CSV وMarkdown برمجيًا.

---

## 6. صفحة 404

الملف: `frontend/src/App.tsx`  
أي مسار غير معروف يعرض **This page does not exist** مع زر **Go to data upload** للعودة إلى `/upload`. المسارات القديمة (`/configure`, `/training`, `/results`, `/export`) تُحوَّل تلقائيًا إلى الصفحات الجديدة.

---

## 9. دورة العمل الكاملة والـ API

### تسلسل الاستخدام

1. **Upload** → `POST /api/upload` أو `POST /api/demo`
2. **Validation** → `GET /api/sessions/{id}` (تأتي مع الرد)
3. **Mapping** → `POST /api/sessions/{id}/mapping`
4. **Insights** → `GET /api/sessions/{id}/insights`
5. **Train** → `POST /api/forecast/train` (يرجع `job_id` فورًا)
6. **Poll** → `GET /api/forecast/jobs/{job_id}` كل ثانيتين
7. **Results** → `GET /api/forecast/results/{job_id}`
8. **Export** → `GET /api/forecast/export/{job_id}/report_pdf` أو `.../forecast_excel`

### جدول كل نقاط النهاية

| Method | Endpoint | الوظيفة |
|---|---|---|
| GET | `/api/health` | فحص حالة السيرفر وإصداره |
| POST | `/api/upload` | رفع حتى 5 ملفات وإنشاء جلسة |
| POST | `/api/demo` | تحميل الملفات التجريبية المرفقة |
| GET | `/api/sessions/{id}` | جلب الجلسة مع الملفات والتحقق |
| POST | `/api/sessions/{id}/mapping` | تعديل ربط الملفات وإعادة التحقق |
| GET | `/api/sessions/{id}/validation` | تقرير التحقق فقط |
| GET | `/api/sessions/{id}/preview/{dataset}` | معاينة صفوف مجموعة بيانات |
| GET | `/api/sessions/{id}/insights` | مؤشرات الإيراد والملخص الشهري وأعلى الفئات/القنوات |
| DELETE | `/api/sessions/{id}` | حذف الجلسة |
| POST | `/api/forecast/configure` | بناء السلسلة وإرجاع الخيارات وفحوص الكفاية (متاح برمجيًا) |
| POST | `/api/forecast/train` | بدء تدريب غير متزامن |
| GET | `/api/forecast/jobs/{job_id}` | حالة الوظيفة والتقدم والسجل |
| GET | `/api/forecast/results/{job_id}` | النتيجة الكاملة |
| GET | `/api/forecast/export/{job_id}/{kind}` | تنزيل تصدير: `report_pdf`, `forecast_excel`, `forecast_csv`, `metrics_csv`, `validation_csv`, `report_md` |
| GET | `/api/forecast/jobs?session_id=` | قائمة الوظائف (اختياري) |
| GET | `/docs` | Swagger UI |
| GET | `/` | واجهة React المبنية |

---

## 10. شرح الكود — أين يوجد كل شيء؟

### 10.1 شجرة المشروع

```
depi_R5/
├── start.bat / start.ps1          ← تشغيل الباك إند + الواجهة المبنية
├── readme.md
├── GUIDE_AR.md                    ← هذا الملف
├── transactions.csv ...           ← البيانات التجريبية الخمسة
├── frontend/                      ← كل كود الواجهة (React + TypeScript)
│   ├── src/
│   │   ├── main.tsx               ← نقطة دخول React
│   │   ├── App.tsx                ← المسارات (Routes)
│   │   ├── state.tsx              ← الحالة العامة + الحفظ في localStorage + polling
│   │   ├── api.ts                 ← كل نداءات HTTP إلى الباك إند
│   │   ├── types.ts               ← أنواع TypeScript + DEFAULT_CONFIG + EXPORT_KINDS
│   │   ├── utils.ts               ← تنسيق الأرقام/التواريخ/النسب
│   │   ├── index.css              ← كل التنسيقات والتصميم المتجاوب
│   │   ├── components/
│   │   │   ├── Layout.tsx         ← الشريط الجانبي والخطوات والشريط العلوي
│   │   │   ├── ui.tsx             ← مكونات مشتركة (Card, Banner, Badge, StatCard…)
│   │   │   └── charts.tsx         ← مخططات Recharts
│   │   └── pages/
│   │       ├── UploadPage.tsx      ← الرفع والربط والتحقق
│   │       ├── InsightsPage.tsx    ← المؤشرات + القصة التجارية + الأفق
│   │       └── ReportPage.tsx      ← التدريب + التقرير + التنزيل
│   ├── vite.config.ts             ← إعداد Vite + proxy /api
│   └── package.json
└── backend/                       ← كل كود السيرفر و ML (Python)
    ├── requirements.txt
    ├── app/
    │   ├── main.py                ← FastAPI + كل الـ routes + تشغيل التدريب في Thread
    │   ├── schemas.py             ← مخططات الطلبات (Pydantic)
    │   ├── config.py              ← المسارات، حدود الملفات، إعدادات التكرارات
    │   ├── store.py               ← الجلسات والوظائف + الحفظ على القرص
    │   ├── datasets.py            ← قراءة CSV/XLSX، الاكتشاف، التنظيف، التحقق
    │   ├── aggregation.py         ← الفلاتر + التجميع الزمني + سياسة الفترات + الشواذ
    │   ├── pipeline.py            ← تجميع خط الأنابيب: configure + training result
    │   ├── engine.py              ← 🧠 كود تعلم الآلة والتقييم والاختيار
    │   ├── insights.py            ← مؤشرات البيانات لصفحة Insights
    │   ├── exports.py             ← بناء PDF/Excel/CSV/Markdown
    │   └── utils.py               ← أدوات مساعدة (تحويل JSON، أرقام)
    ├── tests/                     ← اختبارات pytest
    └── storage/                   ← بيانات الجلسات والوظائف المحفوظة
```

---

### 10.2 الفرونت إند بالتفصيل

| الملف | المسؤولية | تريد تعديل ماذا؟ |
|---|---|---|
| `main.tsx` | تركيب React في `#root` | نقطة البداية فقط |
| `App.tsx` | المسارات: `/upload`, `/insights`, `/report` + تحويل المسارات القديمة | إضافة صفحة أو مسار |
| `state.tsx` | `session`, `config`, `job`, `result`, `serverOnline` + الحفظ في `localStorage` + متابعة الوظائف | منطق الحالة العامة |
| `api.ts` | كل دوال `fetch` + `getInsights` + معالجة الأخطاء + `exportUrl` | إضافة endpoint أو تغيير رسالة خطأ |
| `types.ts` | أشكال البيانات + `DEFAULT_CONFIG` + `EXPORT_KINDS` | تغيير أنواع البيانات أو الإعداد الافتراضي |
| `utils.ts` | `formatNumber`, `formatMoney`, `formatPercent`, `formatDate`, `titleCase` | طريقة عرض الأرقام والتواريخ |
| `components/Layout.tsx` | الشريط الجانبي بثلاث خطوات، الجلسة، حالة السيرفر | التنقل أو شروط فتح الصفحات |
| `components/ui.tsx` | `Card`, `Banner`, `Badge`, `StatCard`, `EmptyState`, `Spinner`, `IssueList`… | الشكل العام للمكونات |
| `components/charts.tsx` | `MonthlyRevenueChart`, `ForecastChart`, `ValidationChart` | الرسوم البيانية (Recharts) |
| `pages/UploadPage.tsx` | الرفع، الربط، التحقق | صفحة البيانات |
| `pages/InsightsPage.tsx` | المؤشرات + القصة التجارية + المخطط الشهري + الملاحظات + اختيار الأفق | صفحة الملخص |
| `pages/ReportPage.tsx` | متابعة التدريب + التقرير + المخطط + الجدول + التنزيل | صفحة التقرير |
| `index.css` | التصميم، الألوان، الاستجابة للشاشات | الشكل البصري |

### تدفق الحالة في الفرونت

```
UploadPage ──setSession()──► state.tsx
                               │
InsightsPage ──api.getInsights──┤
                               │
Train button ──api.startTraining──► job
                               │
state.tsx ──polling──► result
                               │
ReportPage ◄───────────────────┘
```

- `localStorage` يحفظ: `mf.sessionId`, `mf.jobId`, `mf.config`.
- عند تحديث الصفحة تُستعاد الجلسة والوظيفة والنتيجة.
- عند رفع جلسة جديدة: تُمسح الوظيفة والنتيجة القديمة تلقائيًا.

---

### 10.3 الباك إند بالتفصيل

| الملف | المسؤولية |
|---|---|
| `main.py` | تعريف FastAPI، كل الـ routes، رفع الملفات، تشغيل التدريب في Thread منفصل، تقديم واجهة React المبنية مع SPA fallback |
| `schemas.py` | `ForecastConfig`, `ForecastRequest`, `MappingUpdate` |
| `config.py` | مجلدات التخزين، حدود الرفع، `FREQUENCIES`, `DEFAULT_HORIZON`, `BUNDLED_FILES` |
| `store.py` | `Session`, `Job`, `SessionStore`: إنشاء/حفظ/تحميل الجلسات والوظائف، تنقية الملفات القديمة |
| `datasets.py` | قراءة CSV/XLSX، اكتشاف نوع الملف من الاسم والأعمدة، توحيد أسماء الأعمدة، التنظيف، قواعد الجودة، فحوص العلاقات، `validate_session` |
| `aggregation.py` | تطبيق الفلاتر، استبعاد/احتساب الاسترداد، التجميع اليومي/الأسبوعي/الشهري، سياسة الفترات المفقودة، كشف الشواذ، `prepare_series` |
| `pipeline.py` | `build_configure_response` (خيارات + كفاية) و`build_training_result` (يشغّل engine ثم يثري النتيجة بسياق الحملات والقيود) |
| `engine.py` | 🧠 تعريف النماذج، التدريب، المقاييس، التقسيم الزمني، الاختيار، Cross-validation، Holdout، فترات الثقة |
| `insights.py` | `build_insights(session)`: مؤشرات الإيراد، متوسط الطلب، التغطية، النمو، السلسلة الشهرية، أعلى الفئات/القنوات/المنتجات، وملاحظات قصيرة |
| `exports.py` | بناء PDF وExcel وCSV وMarkdown من نتيجة الوظيفة نفسها |
| `utils.py` | تحويل القيم إلى JSON صالح وأدوات رقمية |

---

## 11. كود تعلم الآلة (ML) بالتفصيل

**كل كود ML الأساسي موجود في:** `backend/app/engine.py`

### 11.1 النماذج المتاحة (`MODEL_CATALOG`)

| المفتاح | الاسم في الواجهة | العائلة | الفكرة |
|---|---|---|---|
| `naive` | Naive (last value) | Baseline | يكرر آخر قيمة |
| `seasonal_naive` | Seasonal Naive | Baseline | يكرر قيمة نفس الموسم السابق |
| `moving_average` | Moving Average | Baseline | متوسط آخر الملاحظات |
| `ets` | Exponential Smoothing (ETS) | Statistical | Holt-Winters مع اتجاه وموسمية |
| `sarima` | ARIMA / SARIMA | Statistical | ARIMA مع مكوّن موسمي اختياري |
| `ridge` | Ridge Regression | Machine Learning | انحدار منظم على Lag + إحصاءات متحركة + تقويم |
| `random_forest` | Random Forest | Machine Learning | غابة أشجار على نفس الميزات |
| `gradient_boosting` | Gradient Boosting | Machine Learning | تعزيز تدريجي للأشجار |

> الواجهة المبسطة ترسل دائمًا `models: ["auto"]`، فيدرّب المحرك كل النماذج المتاحة ويختار الأفضل زمنيًا. لا يوجد اختيار يدوي للنموذج في الواجهة، لكن كل النماذج تبقى متاحة عبر الـ API.

### 11.2 توفر النماذج حسب طول السلسلة

دالة `available_models`:

- `seasonal_naive`: يحتاج على الأقل `season_length + 2`
- `ets` و`sarima`: يحتاجان 12 نقطة على الأقل
- `ridge` و`random_forest` و`gradient_boosting`: تحتاج 24 نقطة على الأقل

### 11.3 خطوات التدريب (`train_and_evaluate`)

1. **تجهيز السلسلة** من `pipeline.build_training_result` → `aggregation.prepare_series`.
2. **تقسيم زمني** عبر `_split`:
   - Train في البداية.
   - Validation بعده (بحجم يعتمد على الأفق و15% من التاريخ، وبحد أقصى ثلث التاريخ).
   - Test اختياري في آخر جزء لا يُلمس أثناء اختيار النموذج.
3. **تدريب كل نموذج** على Train فقط عبر `run_model`.
4. **حساب المقاييس** على Validation عبر `compute_metrics`.
5. **اختيار الأفضل** بـ Validation WAPE عبر `_rank_key`.
6. **تفضيل البساطة**: إذا لم يحسّن النموذج المعقد WAPE بنسبة **0.5%** على أفضل Baseline، يُختار الـ Baseline (أي تعادل فعلي فقط).
7. **Cross-validation** زمني (`_rolling_origin_cv`) بنوافذ موسّعة.
8. **Holdout Test** على آخر جزء غير مستخدم في الاختيار.
9. **إعادة تدريب النموذج المختار** على كل التاريخ المتاح.
10. **توليد التوقع + فترات الثقة** 80% و95%.
11. **بناء النتيجة** مع الاتجاه والموسمية والتفسير والتحذيرات.

### 11.4 منع التسريب (Leakage)

- كل التقسيمات زمنية، لا `train_test_split` عشوائي.
- نماذج ML تستخدم `_training_matrix` و`_feature_row` حيث كل ميزة تعتمد على قيم سابقة فقط.
- التوقع المستقبلي لنماذج ML يتم recursively عبر `_recursive_ml_forecast`.
- اختيار النموذج لا يرى بيانات Test.

### 11.5 المقاييس (`compute_metrics`)

| المقياس | المعنى |
|---|---|
| **MAE** | متوسط الخطأ المطلق |
| **RMSE** | جذر متوسط مربعات الخطأ |
| **WAPE** | `sum(|actual - predicted|) / sum(|actual|)` — المقياس الأساسي للاختيار. في الواجهة يُعرض كنسبة مئوية |
| **MAPE** | متوسط نسبة الخطأ المئوية، ولا يُحسب إذا كانت معظم القيم صفرية |
| **MASE** | MAE مقسومًا على متوسط خطأ الـ Naive — أقل من 1 أفضل من التخمين الساذج |

### 11.6 فترات الثقة

- ETS وSARIMA: فترات من النموذج الإحصائي نفسه عند الإمكان.
- النماذج الأخرى والبيسلاين: `_fallback_intervals` بناءً على البواقي، وتتسع مع طول الأفق.
- في كل الحالات هي **تقديرات عدم يقين** وليست حدًا أدنى/أقصى مضمونًا.

### 11.7 أين تعدّل ML؟

| تريد تغيير… | عدّل |
|---|---|
| إضافة نموذج جديد | `MODEL_CATALOG` + `_make_ml_estimator` أو دالة تشغيل + `run_model` في `engine.py` |
| شروط توفر النماذج | `available_models` في `engine.py` |
| المقاييس أو الاختيار | `compute_metrics` / `_rank_key` / `train_and_evaluate` |
| حدود التكرارات والأفق | `FREQUENCIES` و`HORIZON_LIMITS` في `config.py` / `pipeline.py` |
| الميزات (Lags/Windows) | `LAGS`, `ROLL_WINDOWS`, `_feature_spec` في `engine.py` |
| التجميع والفلاتر | `aggregation.py` |
| التحقق من البيانات | `datasets.py` |
| شكل التصدير | `exports.py` |

---

## 12. كيف تُبنى السلسلة؟ (`aggregation.py`)

1. التحقق من وجود `transactions` وعمود `timestamp`.
2. تحويل التواريخ والأرقام، وإسقاط الصفوف غير الصالحة مع تسجيل العدد.
3. تطبيق الفلاتر إن وُجدت (فئة المنتج، قناة الحملة، المنتج، الحملة) — متاحة عبر API وليست ضمن الواجهة المبسطة.
4. معالجة الاسترداد: استبعاد أو احتساب صافي.
5. التجميع حسب `D / W / M`.
6. بناء تقويم كامل بين أول وآخر تاريخ حتى لا تُفقد الفترات الفارغة.
7. تطبيق سياسة الفترات المفقودة مع تعليم الفترات المُقدَّرة.
8. كشف الشواذ إحصائيًا وتعليمها دون حذف.
9. إرجاع سلسلة جاهزة للنموذج + ملخص + تحذيرات.

> رسالة `The selected filters leave no transactions.` تأتي من هنا عندما تكون نتيجة تقاطع الفلاتر صفرًا.

---

## 13. التخزين

- الجلسات: `backend/storage/sessions/<session_id>/`
  - الملفات المرفوعة
  - `meta.json` (الملفات، الربط، التحقق)
- الوظائف: `backend/storage/jobs/<job_id>.json`
  - الحالة، التقدم، السجل، الإعداد، والنتيجة الكاملة.

هذه الملفات تسمح باستعادة الجلسة والنتيجة بعد تحديث المتصفح أو إعادة تشغيل السيرفر.

---

## 14. استكشاف الأخطاء

| المشكلة | الحل |
|---|---|
| **The forecasting server is not responding** | شغّل `start.bat` أو أمر uvicorn واترك النافذة مفتوحة |
| ظهور `WinError 64` أو `Accept failed on a socket` في الطرفية | رسالة asyncio على Windows وليست فشل تدريب. استخدم `start.bat` المحدّث (يضيف `--loop app.loop:selector_loop_factory`) لإخفائها |
| **Not enough history for a defensible forecast** | ارفع تاريخًا أطول؛ الأفق الحالي يومي (30/60/90) ويحتاج سلسلة كافية |
| **Fix the data errors to continue** | صحّح مشكلات التحقق في صفحة Upload قبل المتابعة إلى Insights |
| **Forecast report مقفولة** | يجب بدء تدريب أو وجود نتيجة أولًا؛ ابدأ من صفحة Insights |
| **Download PDF لا يعمل** | تأكد من تثبيت `reportlab` و`matplotlib` (موجودان في `requirements.txt`) ثم أعد تشغيل السيرفر |
| رفع ملف خاطئ | صحّح الـ Mapping من قائمة الملفات، أو ابدأ جلسة جديدة |
| صفحة بيضاء بعد تحديث المتصفح | أعد بناء الواجهة: `cd frontend && npm run build` ثم حدّث الصفحة |

---

## 15. الاختبارات

من مجلد `backend`:

```bat
python -m pytest tests -q
```

تغطي الاختبارات: التجميع، المحرك، التصدير، وحفظ/استعادة الجلسات والوظائف.

---

## 16. مبادئ يجب الحفاظ عليها عند التطوير

- لا توقعات ثابتة أو وهمية؛ كل شيء من النموذج المدرَّب.
- لا تقسيم عشوائي؛ الترتيب الزمني مقدّس.
- لا تعبئة صامتة للفترات المفقودة.
- لا حذف تلقائي للشواذ.
- لا استخدام لبيانات التحقق/الاختبار في التدريب.
- توضيح الفرق بين الفعلي، المتوقع، وفترة الثقة.
- بيانات العملاء لا تُصدَّر أبدًا.
