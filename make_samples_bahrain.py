"""Create made-up Bahrain documents in samples_bahrain/. Every person, company and number is fictional.

Needs a browser, which shapes Arabic properly:
    uv run --with playwright python make_samples_bahrain.py
"""
import csv
import io
import random
from pathlib import Path

from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

OUT = Path("samples_bahrain")
STYLE = """@page { size: A4; margin: 0 } body { margin: 0; padding: 52px 56px; box-sizing: border-box; width: 794px;
background: #fff; color: #1a1a1a; font: 15px/1.6 "Segoe UI", "Noto Naskh Arabic", Tahoma, sans-serif }
h1 { font-size: 21px; margin: 0 0 2px } h2 { font-size: 17px; margin: 22px 0 8px } p { margin: 8px 0; white-space: pre-line }
table { width: 100%; border-collapse: collapse; margin: 14px 0 } td, th { border: 1px solid #999; padding: 6px 9px; text-align: start }"""


def table(*rows, head=True):
    out = ""
    for i, row in enumerate(rows):
        tag = "th" if head and i == 0 else "td"
        out += "<tr>" + "".join(f"<{tag}>{cell}</{tag}>" for cell in row.split("|")) + "</tr>"
    return f"<table>{out}</table>"


def ar(body):
    return f'<div dir="rtl" lang="ar">{body}</div>'


# file: (expected type, should match, note, page). A .jpg becomes a poor phone photo.
DOCUMENTS = {
    "payslip_en.pdf": ("salary_slip", "yes", "English", "<h1>Pearl Coast Contracting W.L.L.</h1><p>Payslip for November 2026\nEmployee: Yusuf Al Amer   Staff no: 0417   Department: Site works</p>" + table("Earnings|BHD", "Basic salary|620.000", "Housing allowance|150.000", "Transport allowance|40.000", "Total earnings|810.000") + table("Deductions|BHD", "Social insurance (SIO)|61.600", "Advance|50.000") + "<h2>Net pay: BHD 698.400</h2><p>Paid to IBAN BH00 XXXX 0000 0000 0041 70 on 27/11/2026</p>"),
    "payslip_ar.pdf": ("salary_slip", "yes", "Arabic", ar("<h1>شركة ساحل اللؤلؤ للمقاولات ذ.م.م</h1><p>قسيمة راتب شهر نوفمبر 2026\nاسم الموظف: يوسف العامر   الرقم الوظيفي: 0417</p>" + table("المستحقات|د.ب", "الراتب الأساسي|620.000", "بدل سكن|150.000", "بدل مواصلات|40.000", "إجمالي المستحقات|810.000") + table("الاستقطاعات|د.ب", "التأمينات الاجتماعية|61.600", "سلفة|50.000") + "<h2>صافي الراتب: 698.400 دينار بحريني</h2>")),
    "payslip_both.jpg": ("salary_slip", "yes", "both languages, poor photo", "<h1>Al Dana Catering | الدانة للتموين</h1><p>Salary slip / قسيمة الراتب   October 2026 / أكتوبر 2026\nName / الاسم: Maryam Hasan</p>" + table("Basic / الأساسي|310.000", "Overtime / العمل الإضافي|24.500", "Absence / غياب|-10.300", "Net salary / صافي الراتب|324.200", head=False)),
    "salary_certificate_ar.pdf": ("salary_slip", "no", "salary certificate, Arabic", ar("<h1>شركة ساحل اللؤلؤ للمقاولات ذ.م.م</h1><p>التاريخ: 3 ديسمبر 2026</p><h2>إلى من يهمه الأمر: شهادة راتب</h2><p>نشهد بأن السيد يوسف العامر يعمل لدينا بوظيفة مشرف موقع منذ 1 مارس 2021، ويتقاضى راتبا شهريا إجماليا قدره 810.000 دينار بحريني.\nأعطيت له هذه الشهادة بناء على طلبه لتقديمها إلى البنك دون أدنى مسؤولية على الشركة.</p><p>مدير الموارد البشرية</p>")),
    "job_offer_en.pdf": ("salary_slip", "no", "job offer", "<h1>Al Dana Catering</h1><p>1 September 2026\n\nDear Maryam Hasan,\nWe are pleased to offer you the position of Kitchen Supervisor in Manama. Your basic salary will be BHD 310.000 a month with one month's paid leave a year. Please sign below to accept this offer.</p>"),
    "statement_en.pdf": ("account_statement", "yes", "English", "<h1>Bank of Dilmun Shores B.S.C.</h1><p>Statement of account   01/11/2026 to 30/11/2026\nAccount holder: Yusuf Al Amer   IBAN: BH00 XXXX 0000 0000 0041 70   Currency: BHD</p>" + table("Date|Description|Debit|Credit|Balance", "01/11|Opening balance|||412.250", "04/11|Card purchase, grocery|18.400||393.850", "11/11|Electricity and water|32.150||361.700", "27/11|Salary, Pearl Coast||698.400|1,060.100", "30/11|Closing balance|||1,060.100")),
    "statement_ar.pdf": ("account_statement", "yes", "Arabic", ar("<h1>بنك شواطئ دلمون ش.م.ب</h1><p>كشف حساب من 01/11/2026 إلى 30/11/2026\nصاحب الحساب: يوسف العامر   العملة: دينار بحريني</p>" + table("التاريخ|البيان|مدين|دائن|الرصيد", "01/11|رصيد افتتاحي|||412.250", "04/11|مشتريات بالبطاقة|18.400||393.850", "11/11|كهرباء وماء|32.150||361.700", "27/11|راتب||698.400|1,060.100", "30/11|الرصيد الختامي|||1,060.100"))),
    "transfer_receipt.jpg": ("account_statement", "no", "single transfer receipt, poor photo", "<h1>Bank of Dilmun Shores B.S.C.</h1><h2>Transfer receipt / إيصال تحويل</h2>" + table("Date / التاريخ|14/11/2026", "From / من|Yusuf Al Amer", "To / إلى|Al Dana Catering", "Amount / المبلغ|BHD 75.000", "Status / الحالة|Completed", head=False)),
    "bank_letter_ar.pdf": ("account_statement", "no", "bank letter, Arabic", ar("<h1>بنك شواطئ دلمون ش.م.ب</h1><p>التاريخ: 2 ديسمبر 2026</p><h2>إلى من يهمه الأمر</h2><p>نفيدكم بأن السيد يوسف العامر عميل لدى البنك منذ عام 2019 ولديه حساب جار قائم حتى تاريخه. أصدر هذا الخطاب بناء على طلب العميل دون أي التزام على البنك.</p>")),
    "cv_en.pdf": ("cv", "yes", "English", "<h1>Layla Al Sabah Nasser</h1><p>Accountant, Riffa, Bahrain   layla@example.com</p><h2>Experience</h2><p>Senior accountant, Pearl Coast Contracting, 2022 to now\nMonth-end closing, VAT returns, a team of three.\nAccounts assistant, Al Dana Catering, 2019 to 2022</p><h2>Education</h2><p>BSc Accounting, 2019</p><h2>Skills</h2><p>Excel, ERP systems, Arabic and English</p>"),
    "cv_ar.pdf": ("cv", "yes", "Arabic", ar("<h1>السيرة الذاتية: ليلى ناصر</h1><p>محاسبة، الرفاع، مملكة البحرين   layla@example.com</p><h2>الخبرات العملية</h2><p>محاسبة أولى، شركة ساحل اللؤلؤ للمقاولات، من 2022 حتى الآن\nمساعدة حسابات، الدانة للتموين، 2019 إلى 2022</p><h2>المؤهلات العلمية</h2><p>بكالوريوس محاسبة، 2019</p><h2>المهارات</h2><p>إكسل، أنظمة تخطيط الموارد، العربية والإنجليزية</p>")),
    "cover_letter_en.pdf": ("cv", "no", "cover letter", "<p>Layla Nasser\n5 December 2026\n\nDear hiring manager,\nI am writing to apply for the post of finance manager that you advertised last week. I have worked in accounting for seven years and I enjoy leading small teams. My CV is attached. I would welcome the chance to meet you.\n\nYours faithfully,\nLayla Nasser</p>"),
    "reference_ar.pdf": ("cv", "no", "reference letter, Arabic", ar("<h1>الدانة للتموين</h1><h2>خطاب توصية</h2><p>عملت الأستاذة ليلى ناصر لدينا بوظيفة مساعدة حسابات من 2019 إلى 2022، وكانت مثالا للالتزام والدقة. نوصي بها لأي جهة ترغب في توظيفها ونتمنى لها التوفيق.</p><p>المدير العام</p>")),
    "invoice_both.pdf": ("invoice", "yes", "both languages, VAT", "<h1>TAX INVOICE / فاتورة ضريبية</h1><p>Gulf Reef Office Supplies W.L.L. / شعاب الخليج للوازم المكتبية ذ.م.م\nCR no: 00000-1   VAT account no: 200000000000000\nInvoice no / رقم الفاتورة: INV-2026-0881   Date / التاريخ: 18/11/2026\nBill to / العميل: Pearl Coast Contracting W.L.L.</p>" + table("Item / الصنف|Qty / الكمية|Price / السعر|Total / المجموع", "A4 paper, box / ورق|20|6.500|130.000", "Printer toner / حبر طابعة|4|28.000|112.000") + table("Subtotal / المجموع قبل الضريبة|242.000", "VAT 10% / ضريبة القيمة المضافة|24.200", "Total due / المبلغ المستحق|BHD 266.200", head=False)),
    "invoice_ar.jpg": ("invoice", "yes", "Arabic, poor photo", ar("<h1>فاتورة ضريبية</h1><p>ورشة النخيل لصيانة المكيفات\nرقم الفاتورة: 1142   التاريخ: 09/11/2026\nالعميل: الدانة للتموين</p>" + table("الوصف|المبلغ د.ب", "صيانة ثلاث وحدات تكييف|90.000", "قطع غيار|35.000", "ضريبة القيمة المضافة 10%|12.500", "الإجمالي المستحق|137.500"))),
    "quotation_en.pdf": ("invoice", "no", "quotation", "<h1>QUOTATION</h1><p>Gulf Reef Office Supplies W.L.L.\nQuotation no: Q-2026-310   Date: 02/11/2026   Valid for 30 days\nFor: Pearl Coast Contracting W.L.L.</p>" + table("Item|Qty|Price|Total", "A4 paper, box|20|6.500|130.000", "Printer toner|4|28.000|112.000") + "<p>Total including VAT: BHD 266.200\nThis is an offer, not a request for payment. Please confirm to place an order.</p>"),
    "delivery_note_ar.pdf": ("invoice", "no", "delivery note, Arabic", ar("<h1>مذكرة تسليم بضاعة</h1><p>شعاب الخليج للوازم المكتبية ذ.م.م\nرقم المذكرة: D-5520   التاريخ: 18/11/2026</p>" + table("الصنف|الكمية المسلمة", "ورق A4 صندوق|20", "حبر طابعة|4") + "<p>استلمت البضاعة المذكورة أعلاه بحالة جيدة.\nاسم المستلم: ....................   التوقيع: ....................</p>")),
    "completion_en.pdf": ("completion_certificate", "yes", "English", "<h1>Certificate of Completion</h1><p>Date: 25 November 2026\nProject: Fit-out of the third floor, Harbour Office Block, Manama\nContract no: HOB-2026-14\n\nThis is to certify that Pearl Coast Contracting W.L.L. has completed all works under the contract above on 20 November 2026, and that the works were inspected and accepted. The defects liability period of twelve months starts on that date.\n\nFor the client: Harbour Property Management\nSigned: Engineer in charge</p>"),
    "completion_ar.jpg": ("completion_certificate", "yes", "Arabic, poor photo", ar("<h1>شهادة إنجاز أعمال</h1><p>التاريخ: 25 نوفمبر 2026\nالمشروع: تجهيز الطابق الثالث، مبنى المرفأ، المنامة\n\nنشهد بأن شركة ساحل اللؤلؤ للمقاولات ذ.م.م قد أنجزت جميع الأعمال المتفق عليها في العقد رقم HOB-2026-14 بتاريخ 20 نوفمبر 2026، وقد تم فحص الأعمال واستلامها.\n\nعن المالك: إدارة عقارات المرفأ</p>")),
    "progress_report_en.pdf": ("completion_certificate", "no", "progress report", "<h1>Monthly progress report</h1><p>Project: Fit-out of the third floor, Harbour Office Block\nContractor: Pearl Coast Contracting W.L.L.   Period: October 2026</p>" + table("Work|Planned|Done", "Partitions|100%|100%", "Electrical|90%|75%", "Flooring|60%|40%") + "<p>Overall progress: 72%. The works are expected to finish on 20 November.</p>"),
    "training_certificate_ar.pdf": ("completion_certificate", "no", "training certificate, Arabic", ar("<h1>شهادة حضور دورة تدريبية</h1><p>يشهد معهد المرجان للتدريب بأن\nليلى ناصر\nقد أتمت بنجاح دورة أساسيات ضريبة القيمة المضافة لمدة 12 ساعة تدريبية في الفترة من 4 إلى 6 أكتوبر 2026.</p>")),
    "approval_en.pdf": ("approval_letter", "yes", "English", "<h1>Seafront Municipality Office</h1><p>Ref: BP/2026/3391   Date: 12 November 2026\nTo: Pearl Coast Contracting W.L.L.\n\nSubject: Approval of building permit application 3391\n\nWe refer to your application dated 20 October 2026. We are pleased to inform you that your application for interior alterations at Harbour Office Block has been approved. The permit is valid for one year from the date of this letter.\n\nPermits Section</p>"),
    "approval_ar.pdf": ("approval_letter", "yes", "Arabic", ar("<h1>مكتب بلدية الواجهة البحرية</h1><p>الرقم: 3391/2026   التاريخ: 12 نوفمبر 2026\nالسادة شركة ساحل اللؤلؤ للمقاولات المحترمين\n\nالموضوع: الموافقة على طلب رخصة بناء رقم 3391\n\nبالإشارة إلى طلبكم المؤرخ 20 أكتوبر 2026، يسرنا إفادتكم بالموافقة على طلب إجراء تعديلات داخلية في مبنى المرفأ، وتسري الرخصة لمدة سنة من تاريخ هذا الخطاب.\n\nقسم الرخص</p>")),
    "under_review_ar.pdf": ("approval_letter", "no", "still being considered, Arabic", ar("<h1>مكتب بلدية الواجهة البحرية</h1><p>التاريخ: 25 أكتوبر 2026\nالسادة شركة ساحل اللؤلؤ للمقاولات المحترمين\n\nالموضوع: طلب رخصة بناء رقم 3391\n\nنفيدكم باستلام طلبكم المؤرخ 20 أكتوبر 2026، وهو قيد الدراسة حاليا. سنوافيكم بالقرار خلال 15 يوم عمل، ولا يجوز البدء بالأعمال قبل صدور الموافقة.</p>")),
    "rejection_en.jpg": ("approval_letter", "no", "rejection, poor photo", "<h1>Seafront Municipality Office</h1><p>Ref: BP/2026/3407   Date: 15 November 2026\nTo: Al Dana Catering\n\nSubject: Your application 3407\n\nWe refer to your application for an outdoor seating permit. After review, we regret to inform you that the application has not been approved, because the pavement is narrower than the minimum width. You may apply again with a revised plan.\n\nPermits Section</p>"),
}


def photo(png: bytes, seed: str) -> Image.Image:
    """A page on a dark desk: slightly turned, soft, unevenly lit and compressed."""
    rng = random.Random(seed)
    page = Image.open(io.BytesIO(png)).convert("RGB")
    page = page.rotate(rng.uniform(-3, 3), expand=True, fillcolor=(72, 66, 60), resample=Image.Resampling.BICUBIC)
    desk = Image.new("RGB", (page.width + 120, page.height + 120), (72, 66, 60))
    desk.paste(page, (60, 60))
    shade = Image.linear_gradient("L").rotate(rng.choice((0, 90, 180))).resize(desk.size)
    desk = Image.composite(desk, desk.point(lambda v: int(v * 0.68)), shade)
    return desk.filter(ImageFilter.GaussianBlur(0.7))


def main() -> None:
    OUT.mkdir(exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge")
        page = browser.new_page(viewport={"width": 794, "height": 1123}, device_scale_factor=1.5)
        for name, (_, _, _, body) in DOCUMENTS.items():
            page.set_content(f"<!doctype html><style>{STYLE}</style>{body}")
            if name.endswith(".pdf"):
                page.pdf(path=OUT / name, format="A4", print_background=True)
            else:
                photo(page.screenshot(), name).save(OUT / name, quality=62)
        browser.close()
    with (OUT / "labels.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["file", "expected_type", "should_match", "note"])
        writer.writerows([name, kind, match, note] for name, (kind, match, note, _) in DOCUMENTS.items())


if __name__ == "__main__":
    main()
