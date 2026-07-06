"""
Generate sample_lab_report.pdf - a realistic blood work / metabolic panel report
for testing the PDF upload and RAG pipeline.

Run: python tests/fixtures/create_sample_pdf.py
Output: tests/fixtures/sample_lab_report.pdf
"""

from fpdf import FPDF
from pathlib import Path

OUT = Path(__file__).parent / "sample_lab_report.pdf"


class LabReportPDF(FPDF):
    def header(self):
        self.set_font("Helvetica", "B", 11)
        self.set_fill_color(30, 90, 160)
        self.set_text_color(255, 255, 255)
        self.cell(0, 10, "CITYCARE DIAGNOSTIC LABORATORY", align="C", fill=True,
                  new_x="LMARGIN", new_y="NEXT")
        self.set_font("Helvetica", "", 9)
        self.set_text_color(80, 80, 80)
        self.cell(0, 5,
                  "123 Medical Plaza, San Francisco, CA 94103  |  Tel: (415) 555-0192  |  CLIA# 05D1234567",
                  align="C", new_x="LMARGIN", new_y="NEXT")
        self.ln(2)
        self.set_text_color(0, 0, 0)

    def footer(self):
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(130, 130, 130)
        self.cell(0, 6,
                  f"Page {self.page_no()} - CONFIDENTIAL: For authorized healthcare provider use only",
                  align="C")


def section(pdf, title):
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_fill_color(220, 230, 245)
    pdf.set_text_color(20, 60, 120)
    pdf.cell(0, 7, f"  {title}", fill=True, new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(1)


def lab_row(pdf, test, result, unit, ref_range, flag=""):
    col_w = [72, 28, 28, 52, 10]
    pdf.set_font("Helvetica", "", 9)
    if flag == "H":
        pdf.set_text_color(180, 0, 0)
    elif flag == "L":
        pdf.set_text_color(0, 100, 180)
    else:
        pdf.set_text_color(0, 0, 0)

    pdf.set_x(10)
    pdf.cell(col_w[0], 5.5, test)
    pdf.cell(col_w[1], 5.5, result, align="R")
    pdf.cell(col_w[2], 5.5, unit, align="C")
    pdf.cell(col_w[3], 5.5, ref_range, align="C")
    if flag:
        pdf.set_text_color(180, 0, 0)
    else:
        pdf.set_text_color(0, 0, 0)
    pdf.cell(col_w[4], 5.5, flag, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)


def lab_header_row(pdf):
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_fill_color(240, 240, 240)
    col_w = [72, 28, 28, 52, 10]
    pdf.set_x(10)
    for label, w in zip(["Test Name", "Result", "Units", "Reference Range", "Flag"], col_w):
        pdf.cell(w, 6, label, fill=True)
    pdf.ln()


def build():
    pdf = LabReportPDF(orientation="P", unit="mm", format="Letter")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.set_margins(10, 18, 10)
    pdf.add_page()

    # Patient & Specimen Info
    section(pdf, "PATIENT INFORMATION")
    pdf.ln(1)
    col1_x, col2_x = 10, 105
    rows = [
        ("Patient Name",      "Jane Smith",              "Patient ID",     "PAT-20260615-001"),
        ("Date of Birth",     "June 15, 1990",           "Age / Sex",      "36 years / Female"),
        ("Ordering Provider", "Dr. Anika Patel, MD",     "NPI",            "1234567890"),
        ("Specimen Type",     "Venous blood",            "Accession #",    "SFO-2026-07-0042"),
        ("Collection Date",   "July 3, 2026  07:45 AM",  "Report Date",    "July 3, 2026  02:30 PM"),
        ("Lab Director",      "Dr. Michael Chen, PhD",   "Diagnosis Code", "Z00.00 - Routine exam"),
    ]
    for l1, v1, l2, v2 in rows:
        pdf.set_x(col1_x)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(35, 5, l1 + ":")
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(60, 5, v1)
        pdf.set_x(col2_x)
        pdf.set_font("Helvetica", "B", 9)
        pdf.cell(30, 5, l2 + ":")
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(0, 5, v2, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # COMPLETE BLOOD COUNT
    section(pdf, "COMPLETE BLOOD COUNT (CBC WITH DIFFERENTIAL)")
    pdf.ln(1)
    lab_header_row(pdf)
    cbc = [
        ("WBC (White Blood Cells)",          "7.2",   "10e3/uL",   "4.5 - 11.0",   ""),
        ("RBC (Red Blood Cells)",             "4.45",  "10e6/uL",   "3.80 - 5.10",  ""),
        ("Hemoglobin",                        "11.8",  "g/dL",      "12.0 - 16.0",  "L"),
        ("Hematocrit",                        "36.5",  "%",         "36.0 - 46.0",  ""),
        ("MCV (Mean Corpuscular Volume)",     "82",    "fL",        "80 - 100",     ""),
        ("MCH",                               "26.5",  "pg",        "27.0 - 33.0",  "L"),
        ("MCHC",                              "32.3",  "g/dL",      "32.0 - 36.0",  ""),
        ("Platelets",                         "248",   "10e3/uL",   "150 - 400",    ""),
        ("Neutrophils",                       "62",    "%",         "45 - 75",      ""),
        ("Lymphocytes",                       "28",    "%",         "20 - 40",      ""),
        ("Monocytes",                         "7",     "%",         "2 - 10",       ""),
        ("Eosinophils",                       "2",     "%",         "1 - 6",        ""),
        ("Basophils",                         "1",     "%",         "0 - 1",        ""),
    ]
    for row in cbc:
        lab_row(pdf, *row)
    pdf.ln(3)

    # COMPREHENSIVE METABOLIC PANEL
    section(pdf, "COMPREHENSIVE METABOLIC PANEL (CMP)")
    pdf.ln(1)
    lab_header_row(pdf)
    cmp_rows = [
        ("Glucose (Fasting)",                 "102",   "mg/dL",     "70 - 99",      "H"),
        ("BUN (Blood Urea Nitrogen)",          "14",    "mg/dL",     "7 - 20",       ""),
        ("Creatinine",                         "0.78",  "mg/dL",     "0.50 - 1.10",  ""),
        ("eGFR",                               "98",    "mL/min",    "> 60",         ""),
        ("Sodium",                             "139",   "mEq/L",     "136 - 145",    ""),
        ("Potassium",                          "4.1",   "mEq/L",     "3.5 - 5.1",    ""),
        ("Chloride",                           "101",   "mEq/L",     "98 - 107",     ""),
        ("CO2 (Bicarbonate)",                  "24",    "mEq/L",     "22 - 29",      ""),
        ("Calcium",                            "9.4",   "mg/dL",     "8.5 - 10.5",   ""),
        ("Total Protein",                      "7.2",   "g/dL",      "6.3 - 8.2",    ""),
        ("Albumin",                            "4.1",   "g/dL",      "3.5 - 5.0",    ""),
        ("Total Bilirubin",                    "0.6",   "mg/dL",     "0.2 - 1.2",    ""),
        ("ALT (Alanine Aminotransferase)",      "22",    "U/L",       "7 - 40",       ""),
        ("AST (Aspartate Aminotransferase)",    "19",    "U/L",       "10 - 40",      ""),
        ("Alkaline Phosphatase",               "72",    "U/L",       "44 - 147",     ""),
    ]
    for row in cmp_rows:
        lab_row(pdf, *row)
    pdf.ln(3)

    # LIPID PANEL
    section(pdf, "LIPID PANEL (FASTING)")
    pdf.ln(1)
    lab_header_row(pdf)
    lipid = [
        ("Total Cholesterol",                 "214",   "mg/dL",     "< 200",        "H"),
        ("HDL Cholesterol (Good)",            "52",    "mg/dL",     "> 50 (women)", ""),
        ("LDL Cholesterol (Bad)",             "138",   "mg/dL",     "< 100 optimal","H"),
        ("VLDL Cholesterol",                  "24",    "mg/dL",     "5 - 40",       ""),
        ("Triglycerides",                     "118",   "mg/dL",     "< 150",        ""),
        ("Total Cholesterol / HDL Ratio",     "4.1",   "",          "< 5.0",        ""),
        ("LDL / HDL Ratio",                   "2.65",  "",          "< 3.5",        ""),
    ]
    for row in lipid:
        lab_row(pdf, *row)
    pdf.ln(3)

    # THYROID FUNCTION
    section(pdf, "THYROID FUNCTION")
    pdf.ln(1)
    lab_header_row(pdf)
    thyroid = [
        ("TSH (Thyroid Stimulating Hormone)", "3.2",   "uIU/mL",    "0.40 - 4.50",  ""),
        ("Free T4 (Thyroxine)",               "1.1",   "ng/dL",     "0.80 - 1.80",  ""),
    ]
    for row in thyroid:
        lab_row(pdf, *row)
    pdf.ln(3)

    # DIABETES MARKERS
    section(pdf, "DIABETES MARKERS")
    pdf.ln(1)
    lab_header_row(pdf)
    diabetes = [
        ("HbA1c (Glycated Hemoglobin)",       "5.9",   "%",         "< 5.7 normal; 5.7-6.4 prediabetes", "H"),
        ("Fasting Insulin",                   "9.2",   "uIU/mL",   "2.0 - 19.6",   ""),
        ("HOMA-IR (Insulin Resistance)",      "2.35",  "",          "< 2.5 normal", ""),
    ]
    for row in diabetes:
        lab_row(pdf, *row)
    pdf.ln(3)

    # VITAMINS & MINERALS
    section(pdf, "VITAMINS & MINERALS")
    pdf.ln(1)
    lab_header_row(pdf)
    vitamins = [
        ("Vitamin D (25-OH)",                 "22",    "ng/mL",     "30 - 80",      "L"),
        ("Vitamin B12",                       "410",   "pg/mL",     "200 - 900",    ""),
        ("Folate (Serum)",                    "12.4",  "ng/mL",     "3.4 - 40.0",   ""),
        ("Iron (Serum)",                      "72",    "ug/dL",     "60 - 170",     ""),
        ("TIBC (Total Iron Binding Cap.)",    "388",   "ug/dL",     "250 - 370",    "H"),
        ("Ferritin",                          "14",    "ng/mL",     "12 - 150",     ""),
        ("Transferrin Saturation",            "19",    "%",         "20 - 50",      "L"),
        ("Magnesium",                         "2.1",   "mg/dL",     "1.7 - 2.5",    ""),
        ("Zinc",                              "88",    "ug/dL",     "60 - 120",     ""),
    ]
    for row in vitamins:
        lab_row(pdf, *row)
    pdf.ln(3)

    # ASSESSMENT & RECOMMENDATIONS
    section(pdf, "CLINICAL ASSESSMENT & RECOMMENDATIONS")
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_x(10)
    pdf.cell(0, 5, "Summary of Findings:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)

    findings = [
        ("Borderline high fasting glucose (102 mg/dL) and HbA1c (5.9%) indicate PREDIABETES range. "
         "Recommend: dietary modification (reduce refined carbohydrates), 150 min/week moderate "
         "exercise, retest HbA1c in 3 months."),
        ("LDL Cholesterol elevated at 138 mg/dL (optimal < 100 for this age/risk profile). "
         "Recommend: Mediterranean diet, omega-3 supplementation, retest lipids in 6 months."),
        ("Mild anemia pattern: Hemoglobin 11.8 g/dL (slightly below normal), low MCH, low "
         "transferrin saturation. Pattern consistent with mild iron-deficiency anemia. "
         "Recommend: iron-rich diet, consider oral ferrous sulfate 325mg daily. "
         "Recheck CBC + iron studies in 8 weeks."),
        ("Vitamin D insufficiency (22 ng/mL). Recommend: Vitamin D3 2000 IU daily, "
         "retest in 12 weeks."),
    ]
    for finding in findings:
        pdf.set_x(12)
        pdf.multi_cell(0, 5, "- " + finding)
        pdf.ln(1)

    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_x(10)
    pdf.cell(0, 5, "Follow-up Plan:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    followup = [
        "Retest HbA1c, fasting glucose: 3 months",
        "Retest lipid panel: 6 months",
        "Retest CBC + iron studies: 8 weeks",
        "Retest Vitamin D: 12 weeks",
        "Refer to registered dietitian for diabetes prevention counseling",
    ]
    for item in followup:
        pdf.set_x(12)
        pdf.cell(0, 5, "- " + item, new_x="LMARGIN", new_y="NEXT")

    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(100, 100, 100)
    pdf.set_x(10)
    pdf.multi_cell(0, 4,
        "This report is intended for the ordering provider only. Results should be interpreted "
        "in the clinical context of the patient. Reference ranges are age/sex adjusted where "
        "applicable. Flagged values (H=High, L=Low) are outside the laboratory reference interval.")
    pdf.set_text_color(0, 0, 0)

    pdf.output(str(OUT))
    size_kb = OUT.stat().st_size // 1024
    print(f"Created: {OUT}  ({size_kb} KB)")


if __name__ == "__main__":
    build()
