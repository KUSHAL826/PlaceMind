"""Database-driven Placement Analytics & PDF/Excel Export service."""

from __future__ import annotations

import io
import statistics
from typing import Any

from fpdf import FPDF, XPos, YPos
from openpyxl import Workbook

from app.repositories import RepositoryRegistry

PLACED_OFFER_STATUSES = {
    "selected",
    "offer_received",
    "offer_accepted",
    "joined",
}


class AnalyticsService:
    """Computes real-time statistics directly from persisted database records."""

    def __init__(self, repos: RepositoryRegistry, drive_service: Any = None) -> None:
        self.repos = repos
        self.drive_service = drive_service

    def compute_overview(
        self,
        college_id: str,
        *,
        batch_id: str | None = None,
        branch: str | None = None,
        company_id: str | None = None,
        drive_id: str | None = None,
    ) -> dict[str, Any]:
        prefetch = getattr(self.repos.db, "prefetch", None)
        if callable(prefetch):
            prefetch(
                [
                    ("batches", {"college_id": college_id}),
                    ("companies", {"college_id": college_id}),
                    ("students", {"college_id": college_id, "status": "active"}),
                    ("applications", {"college_id": college_id}),
                    ("student_placements", {"college_id": college_id}),
                ]
            )
        batches = {
            b["id"]: b for b in self.repos.batches.list(college_id, order_by=None)
        }
        companies = {
            c["id"]: c for c in self.repos.companies.list(college_id, order_by=None)
        }
        all_students = self.repos.students.list(
            college_id, {"status": "active"}, order_by=None
        )
        upper_branch = branch.strip().upper() if branch else ""

        filtered_students = [
            s
            for s in all_students
            if (not batch_id or s.get("batch_id") == batch_id)
            and (
                not upper_branch
                or str(s.get("branch", "")).strip().upper() == upper_branch
            )
        ]
        student_map = {s["id"]: s for s in filtered_students}
        student_ids = set(student_map.keys())

        # Eligible student count (for selected drive, or overall students in open drives)
        eligible_students_count = len(filtered_students)
        if drive_id and self.drive_service:
            try:
                dr = self.drive_service.get_drive(college_id, drive_id)
                eligible_students_count = sum(
                    1
                    for s in filtered_students
                    if self.drive_service.evaluate_student_eligibility(
                        college_id, dr, s
                    )["eligible"]
                )
            except Exception:
                eligible_students_count = 0

        # Applications
        apps = self.repos.applications.list(college_id, order_by=None)
        filtered_apps = [
            a
            for a in apps
            if a["student_id"] in student_ids
            and (not drive_id or a["drive_id"] == drive_id)
            and (not company_id or self._drive_company(college_id, a["drive_id"]) == company_id)
        ]
        applicant_ids = {a["student_id"] for a in filtered_apps}
        shortlisted_ids = {
            a["student_id"]
            for a in filtered_apps
            if a.get("status")
            in {
                "admin_shortlisted",
                "selected",
                "offer_received",
                "offer_accepted",
                "joined",
            }
        }

        # Placements / Offers
        placements = self.repos.placements.list(college_id, order_by=None)
        filtered_placements = [
            p
            for p in placements
            if p["student_id"] in student_ids
            and (not company_id or p["company_id"] == company_id)
            and (not drive_id or p.get("drive_id") == drive_id)
        ]

        valid_offers = [
            p
            for p in filtered_placements
            if p.get("offer_status") in PLACED_OFFER_STATUSES
        ]
        # Distinct placed students (Prompt requirement: placement % counts distinct students, NOT offers!)
        placed_student_ids = {p["student_id"] for p in valid_offers}
        offer_received_student_ids = {
            p["student_id"]
            for p in valid_offers
            if p.get("offer_status") in {"offer_received", "offer_accepted", "joined"}
        }
        accepted_student_ids = {
            p["student_id"]
            for p in valid_offers
            if p.get("offer_status") in {"offer_accepted", "joined"}
        }
        joined_student_ids = {
            p["student_id"]
            for p in valid_offers
            if p.get("offer_status") == "joined"
        }

        total_students = len(filtered_students)
        placement_pct = (
            round((len(placed_student_ids) / total_students) * 100, 2)
            if total_students > 0
            else 0.0
        )

        # CTC stats
        ctcs = [
            float(p["ctc_lpa"])
            for p in valid_offers
            if p.get("ctc_lpa") is not None and float(p["ctc_lpa"]) > 0
        ]
        highest_ctc = round(max(ctcs), 2) if ctcs else 0.0
        average_ctc = round(sum(ctcs) / len(ctcs), 2) if ctcs else 0.0
        median_ctc = round(statistics.median(ctcs), 2) if ctcs else 0.0

        # Multiple-offer count
        offers_per_student: dict[str, int] = {}
        for p in valid_offers:
            sid = p["student_id"]
            offers_per_student[sid] = offers_per_student.get(sid, 0) + 1
        multiple_offer_students = sum(
            1 for cnt in offers_per_student.values() if cnt > 1
        )

        # Internship vs Full-time breakdown
        internship_offers = [
            p
            for p in valid_offers
            if p.get("employment_type") == "Internship"
            or "Internship" in str(p.get("opportunity_category", ""))
        ]
        fulltime_offers = [
            p for p in valid_offers if p.get("employment_type") == "Full-time"
        ]

        # Batch-wise breakdown
        batch_stats: list[dict[str, Any]] = []
        for bid, b in batches.items():
            if batch_id and bid != batch_id:
                continue
            b_students = [s for s in filtered_students if s.get("batch_id") == bid]
            b_student_ids = {s["id"] for s in b_students}
            b_placed = {p["student_id"] for p in valid_offers if p["student_id"] in b_student_ids}
            b_ctcs = [
                float(p["ctc_lpa"])
                for p in valid_offers
                if p["student_id"] in b_student_ids and p.get("ctc_lpa")
            ]
            batch_stats.append(
                {
                    "batch_id": bid,
                    "batch_name": b["name"],
                    "status": b["status"],
                    "total_students": len(b_students),
                    "placed_students": len(b_placed),
                    "placement_percentage": round(
                        (len(b_placed) / len(b_students)) * 100, 2
                    )
                    if b_students
                    else 0.0,
                    "average_ctc": round(sum(b_ctcs) / len(b_ctcs), 2) if b_ctcs else 0.0,
                    "highest_ctc": round(max(b_ctcs), 2) if b_ctcs else 0.0,
                }
            )

        # Branch-wise breakdown
        branches_seen = sorted({s["branch"] for s in filtered_students})
        branch_stats: list[dict[str, Any]] = []
        for br in branches_seen:
            br_students = [s for s in filtered_students if s["branch"] == br]
            br_ids = {s["id"] for s in br_students}
            br_placed = {p["student_id"] for p in valid_offers if p["student_id"] in br_ids}
            br_ctcs = [
                float(p["ctc_lpa"])
                for p in valid_offers
                if p["student_id"] in br_ids and p.get("ctc_lpa")
            ]
            branch_stats.append(
                {
                    "branch": br,
                    "total_students": len(br_students),
                    "placed_students": len(br_placed),
                    "placement_percentage": round(
                        (len(br_placed) / len(br_students)) * 100, 2
                    )
                    if br_students
                    else 0.0,
                    "average_ctc": round(sum(br_ctcs) / len(br_ctcs), 2) if br_ctcs else 0.0,
                }
            )

        # Company-wise breakdown
        company_stats_map: dict[str, dict[str, Any]] = {}
        for p in valid_offers:
            cid = p["company_id"]
            comp = companies.get(cid, {})
            entry = company_stats_map.setdefault(
                cid,
                {
                    "company_id": cid,
                    "company_name": comp.get("name", "Unknown"),
                    "total_offers": 0,
                    "distinct_students": set(),
                    "ctcs": [],
                    "joined": 0,
                },
            )
            entry["total_offers"] += 1
            entry["distinct_students"].add(p["student_id"])
            if p.get("ctc_lpa"):
                entry["ctcs"].append(float(p["ctc_lpa"]))
            if p.get("offer_status") == "joined":
                entry["joined"] += 1

        company_stats = [
            {
                "company_id": cid,
                "company_name": val["company_name"],
                "total_offers": val["total_offers"],
                "students_selected": len(val["distinct_students"]),
                "joined": val["joined"],
                "highest_ctc": round(max(val["ctcs"]), 2) if val["ctcs"] else 0.0,
                "average_ctc": round(sum(val["ctcs"]) / len(val["ctcs"]), 2)
                if val["ctcs"]
                else 0.0,
            }
            for cid, val in company_stats_map.items()
        ]
        company_stats.sort(key=lambda x: x["total_offers"], reverse=True)

        return {
            "summary": {
                "registered_students": total_students,
                "eligible_students": eligible_students_count,
                "applicants": len(applicant_ids),
                "shortlisted_students": len(shortlisted_ids),
                "selected_students": len(placed_student_ids),
                "students_with_offers": len(offer_received_student_ids),
                "students_accepted": len(accepted_student_ids),
                "students_joined": len(joined_student_ids),
                "total_offers_issued": len(valid_offers),
                "multiple_offer_students": multiple_offer_students,
                "placement_percentage": placement_pct,
                "highest_ctc_lpa": highest_ctc,
                "average_ctc_lpa": average_ctc,
                "median_ctc_lpa": median_ctc,
                "internship_offers": len(internship_offers),
                "fulltime_offers": len(fulltime_offers),
                "total_companies": len(companies),
                "total_drives": self.repos.drives.count(college_id),
            },
            "batch_wise": batch_stats,
            "branch_wise": branch_stats,
            "company_wise": company_stats,
        }

    def _drive_company(self, college_id: str, drive_id: str) -> str:
        dr = self.repos.drives.get(college_id, drive_id)
        return dr["company_id"] if dr else ""

    def export_analytics_excel(self, overview: dict[str, Any]) -> bytes:
        wb = Workbook()
        ws = wb.active
        ws.title = "Summary"
        ws.append(["Metric", "Value"])
        for k, v in overview["summary"].items():
            ws.append([k.replace("_", " ").title(), v])

        ws_batch = wb.create_sheet("Batch Wise")
        ws_batch.append(
            ["Batch", "Status", "Total Students", "Placed Students", "Placement %", "Avg CTC", "Highest CTC"]
        )
        for b in overview["batch_wise"]:
            ws_batch.append(
                [
                    b["batch_name"],
                    b["status"],
                    b["total_students"],
                    b["placed_students"],
                    b["placement_percentage"],
                    b["average_ctc"],
                    b["highest_ctc"],
                ]
            )

        ws_branch = wb.create_sheet("Branch Wise")
        ws_branch.append(
            ["Branch", "Total Students", "Placed Students", "Placement %", "Avg CTC"]
        )
        for br in overview["branch_wise"]:
            ws_branch.append(
                [
                    br["branch"],
                    br["total_students"],
                    br["placed_students"],
                    br["placement_percentage"],
                    br["average_ctc"],
                ]
            )

        ws_comp = wb.create_sheet("Company Wise")
        ws_comp.append(
            ["Company", "Total Offers", "Students Selected", "Joined", "Avg CTC", "Highest CTC"]
        )
        for c in overview["company_wise"]:
            ws_comp.append(
                [
                    c["company_name"],
                    c["total_offers"],
                    c["students_selected"],
                    c["joined"],
                    c["average_ctc"],
                    c["highest_ctc"],
                ]
            )

        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def export_analytics_pdf(
        self, college_name: str, overview: dict[str, Any]
    ) -> bytes:
        pdf = FPDF()
        pdf.set_auto_page_break(auto=True, margin=15)
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 16)
        pdf.cell(
            0,
            10,
            f"PlaceMind Placement Analytics - {college_name}",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.set_font("Helvetica", "", 10)
        pdf.ln(3)

        pdf.set_font("Helvetica", "B", 12)
        pdf.cell(0, 8, "Executive Summary", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", "", 10)
        for k, v in overview["summary"].items():
            pdf.cell(95, 7, k.replace("_", " ").title(), border=1)
            pdf.cell(95, 7, str(v), border=1, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        if overview["batch_wise"]:
            pdf.ln(5)
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 8, "Batch-Wise Statistics", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font("Helvetica", "", 10)
            for b in overview["batch_wise"]:
                line = (
                    f"{b['batch_name']} ({b['status']}): "
                    f"{b['placed_students']}/{b['total_students']} placed "
                    f"({b['placement_percentage']}%), Avg CTC {b['average_ctc']} LPA"
                )
                pdf.cell(0, 7, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        if overview["branch_wise"]:
            pdf.ln(5)
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 8, "Branch-Wise Statistics", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font("Helvetica", "", 10)
            for br in overview["branch_wise"]:
                line = (
                    f"{br['branch']}: {br['placed_students']}/{br['total_students']} placed "
                    f"({br['placement_percentage']}%), Avg CTC {br['average_ctc']} LPA"
                )
                pdf.cell(0, 7, line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

        return bytes(pdf.output())
