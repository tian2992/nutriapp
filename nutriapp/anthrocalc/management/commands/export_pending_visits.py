import csv
from collections import defaultdict
from datetime import datetime
from io import StringIO

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from anthrocalc.models import Community, Patient, Visit
from anthrocalc.person_utils import calculate_age_at_date


def _local_day(value):
    if value is None:
        return None
    if timezone.is_aware(value):
        return timezone.localtime(value).date()
    return value.date()


def _edad(patient, on):
    months = calculate_age_at_date(patient, on).get("months")
    if months is None:
        return ""
    years, rem = divmod(months, 12)
    if years and rem:
        return f"{years} años {rem} meses"
    if years:
        return f"{years} años"
    return f"{rem} meses"


def _community(value):
    """A community by primary key when `value` is all digits, otherwise by name."""
    if str(value).isdigit():
        community = Community.objects.filter(pk=int(value)).first()
        if community is None:
            raise CommandError(f"No community with id {value}.")
        return community
    community = Community.objects.filter(name__iexact=value).first()
    if community is None:
        raise CommandError(f"No community named {value!r}.")
    return community


class Command(BaseCommand):
    help = (
        "CSV of children with no visit on the given dates, plus how many visits "
        "they have and the dates of those visits."
    )

    def add_arguments(self, parser):
        parser.add_argument("community", help="Community name or id.")
        parser.add_argument(
            "dates",
            nargs="+",
            metavar="YYYY-MM-DD",
            help="Days of this turn. A child seen on any of them is left out.",
        )
        parser.add_argument(
            "--output",
            default="",
            help="CSV file to write. Omit to write the CSV to stdout.",
        )

    def handle(self, *args, **options):
        try:
            turn_days = sorted(datetime.strptime(value, "%Y-%m-%d").date() for value in options["dates"])
        except ValueError as exc:
            raise CommandError(f"Dates must be YYYY-MM-DD ({exc}).") from exc
        turn = set(turn_days)
        first_day, last_day = turn_days[0], turn_days[-1]

        community = _community(options["community"])

        by_patient = defaultdict(list)
        per_day = {day: 0 for day in turn_days}
        for visit in Visit.objects.filter(patient__family__community=community).order_by("date", "id"):
            by_patient[visit.patient_id].append(visit)
            day = _local_day(visit.date)
            if day in per_day:
                per_day[day] += 1

        previous_day = None
        for visits in by_patient.values():
            for visit in visits:
                day = _local_day(visit.date)
                if day and day < first_day and (previous_day is None or day > previous_day):
                    previous_day = day

        rows = []
        seen = already_after = 0
        for patient in Patient.objects.filter(family__community=community).select_related("family"):
            visits = by_patient.get(patient.id, [])
            days = []
            seen_days = set()
            for visit in visits:
                day = _local_day(visit.date)
                if day is None or day in seen_days:
                    continue
                seen_days.add(day)
                days.append(day)
            if seen_days & turn:
                seen += 1
                continue
            if any(day > last_day for day in days):
                already_after += 1
                continue
            came_prev = previous_day in seen_days if previous_day else False
            tutor = (patient.mother_name or "").strip()
            if not tutor and patient.family_id:
                tutor = (patient.family.responsible_name or "").strip()
            rows.append(
                (
                    not came_prev,
                    tutor.casefold(),
                    patient.name.casefold(),
                    [
                        patient.code,
                        patient.name,
                        tutor,
                        patient.dob.isoformat() if patient.dob else "",
                        _edad(patient, last_day),
                        patient.gender,
                        len(visits),
                        "; ".join(day.isoformat() for day in days),
                        days[-1].isoformat() if days else "",
                        previous_day.isoformat() if previous_day else "",
                        "Sí" if came_prev else "No",
                    ],
                )
            )

        rows.sort(key=lambda row: row[:3])
        buffer = StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Código",
                "Nombre",
                "Madre / tutor",
                "Fecha de nacimiento",
                "Edad",
                "Sexo",
                "Cantidad de visitas",
                "Periodos de visita",
                "Última visita",
                "Jornada anterior",
                "Vino a la jornada anterior",
            ]
        )
        for row in rows:
            writer.writerow(row[3])
        payload = "\ufeff" + buffer.getvalue()

        output = options["output"]
        if output:
            with open(output, "w", encoding="utf-8", newline="") as handle:
                handle.write(payload)
            self.stdout.write(self.style.SUCCESS(f"Wrote {len(rows)} rows to {output}"))
        else:
            self.stdout.write(payload, ending="")

        counts = ", ".join(f"{per_day[day]} on {day.isoformat()}" for day in turn_days)
        came_prev_n = sum(1 for row in rows if row[3][-1] == "Sí")
        self.stderr.write(
            f"{community.name}: {counts}; {seen} children already seen; {len(rows)} pending "
            f"({came_prev_n} came on the previous round, {previous_day})."
        )
        if already_after:
            self.stderr.write(f"Left out because they have a visit after {last_day}: {already_after}.")
        if not any(per_day.values()):
            self.stderr.write(
                self.style.WARNING(
                    "No visits on those dates. Check the dates before using this list."
                )
            )
