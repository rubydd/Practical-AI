"""Standalone Policy RAG builder and mock-input runner."""
import argparse
import json

from services.email_generator import generate_email
from services.policy_ingestion import build_index
from services.rag import AttendanceInput


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rebuild", action="store_true", help="Rebuild the local index and exit.")
    parser.add_argument("--source", help="Path to the local Word policy.")
    parser.add_argument("--index", help="Path to the local JSON vector index.")
    parser.add_argument("--student-name", default="Sample Student")
    parser.add_argument("--course-code", default="ISOM5460")
    parser.add_argument("--section", default="L1")
    parser.add_argument("--attendance-date")
    parser.add_argument("--session-number", type=int)
    parser.add_argument("--absences", type=int)
    parser.add_argument("--status", choices=["Absent", "Present", "Pending"])
    parser.add_argument("--course-sessions", type=int)
    parser.add_argument("--exception-reported", action="store_true")
    args = parser.parse_args()
    if args.rebuild:
        index = build_index(args.source, args.index)
        print(f'Indexed {len(index["chunks"])} policy and template chunks.')
        return
    if args.attendance_date is None or args.session_number is None or args.absences is None:
        parser.error("Supply --attendance-date, --session-number, and --absences, or use --rebuild.")
    status = args.status or ("Absent" if args.absences else "Present")
    attendance = AttendanceInput(args.course_code, args.session_number, args.section,
                                 args.attendance_date, status, args.absences,
                                 args.course_sessions, args.exception_reported)
    result = generate_email(attendance, args.student_name, source=args.source, target=args.index)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
