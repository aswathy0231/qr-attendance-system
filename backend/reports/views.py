from django.utils import timezone

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status

from accounts.permissions import IsStudent, IsTeacher
from students.models import Student
from teachers.models import Teacher
from admins.models import SubjectAssignment
from subjects.models import Subject
from attendance.models import Attendance, AttendanceSession


def build_attendance_summary(student, assignments=None):
    """
    Build attendance totals for a student's current class.

    Only ended sessions are included. Absence is derived when no
    attendance record exists for the student in an eligible session.
    """

    if assignments is None:
        assignments = SubjectAssignment.objects.filter(
            class_id=student.class_id
        )

    assignment_ids = list(
        assignments.values_list('assignment_id', flat=True)
    )

    sessions = AttendanceSession.objects.filter(
        assignment_id__in=assignment_ids,
        status='Ended',
    ).order_by('-start_time')

    total_sessions = sessions.count()

    present_session_ids = set(
        Attendance.objects.filter(
            student_id=student.student_id,
            session_id__in=sessions.values('session_id'),
            status='Present',
        ).values_list('session_id', flat=True)
    )

    attended = len(present_session_ids)
    absent = max(total_sessions - attended, 0)

    percentage = (
        round((attended / total_sessions) * 100, 2)
        if total_sessions
        else 0.0
    )

    return {
        'student_id': student.student_id,
        'student_name': student.full_name,
        'class_id': student.class_id,
        'total_sessions': total_sessions,
        'present': attended,
        'absent': absent,
        'attendance_percentage': percentage,
    }


class StudentAttendanceReportView(APIView):
    permission_classes = [IsAuthenticated, IsStudent]

    def get(self, request):
        user_id = request.auth.get('user_id')

        if not user_id:
            return Response(
                {'error': 'Invalid authentication token'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            student = Student.objects.get(user_id=user_id)
        except Student.DoesNotExist:
            return Response(
                {'error': 'Student record not found'},
                status=status.HTTP_404_NOT_FOUND,
            )

        summary = build_attendance_summary(student)

        assignments = SubjectAssignment.objects.filter(
            class_id=student.class_id
        )
        assignment_ids = list(
            assignments.values_list('assignment_id', flat=True)
        )

        sessions = AttendanceSession.objects.filter(
            assignment_id__in=assignment_ids,
            status='Ended',
        ).order_by('-start_time')

        records = []

        for session in sessions:
            try:
                assignment = SubjectAssignment.objects.get(
                    assignment_id=session.assignment_id
                )
                subject = Subject.objects.get(
                    subject_id=assignment.subject_id
                )
            except (SubjectAssignment.DoesNotExist, Subject.DoesNotExist):
                continue

            attendance = Attendance.objects.filter(
                session_id=session.session_id,
                student_id=student.student_id,
            ).first()

            records.append({
                'session_id': session.session_id,
                'subject': subject.subject_name,
                'date': timezone.localtime(
                    session.start_time
                ).strftime('%d %B %Y'),
                'status': (
                    attendance.status
                    if attendance and attendance.status
                    else 'Absent'
                ),
            })

        return Response({
            'summary': summary,
            'records': records,
        })


class TeacherAttendanceReportView(APIView):
    permission_classes = [IsAuthenticated, IsTeacher]

    def get(self, request):
        user_id = request.auth.get('user_id')

        if not user_id:
            return Response(
                {'error': 'Invalid authentication token'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            teacher = Teacher.objects.get(user_id=user_id)
        except Teacher.DoesNotExist:
            return Response(
                {'error': 'Teacher record not found'},
                status=status.HTTP_404_NOT_FOUND,
            )

        assignments = SubjectAssignment.objects.filter(
            teacher_id=teacher.teacher_id
        )

        reports = []

        for assignment in assignments:
            try:
                subject = Subject.objects.get(
                    subject_id=assignment.subject_id
                )
            except Subject.DoesNotExist:
                continue

            students = Student.objects.filter(
                class_id=assignment.class_id
            )

            sessions = AttendanceSession.objects.filter(
                assignment_id=assignment.assignment_id,
                status='Ended',
            )

            total_sessions = sessions.count()
            student_count = students.count()
            student_reports = []

            for student in students:
                summary = build_attendance_summary(
                    student,
                    assignments=SubjectAssignment.objects.filter(
                        assignment_id=assignment.assignment_id
                    ),
                )
                student_reports.append(summary)

            total_possible = total_sessions * student_count

            # Count only present records belonging to students
            # currently assigned to this subject's class.
            total_present = Attendance.objects.filter(
                session_id__in=sessions.values('session_id'),
                student_id__in=students.values('student_id'),
                status='Present',
            ).count()

            reports.append({
                'assignment_id': assignment.assignment_id,
                'subject': subject.subject_name,
                'class_id': assignment.class_id,
                'total_sessions': total_sessions,
                'student_count': student_count,
                'total_present': total_present,
                'total_absent': max(
                    total_possible - total_present,
                    0,
                ),
                'attendance_percentage': (
                    round(
                        (total_present / total_possible) * 100,
                        2,
                    )
                    if total_possible
                    else 0.0
                ),
                'students': student_reports,
            })

        return Response({'reports': reports})
