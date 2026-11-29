
import csv

from django.shortcuts import render, redirect
from django.http import HttpResponse
from django.utils import timezone

from .models import Teacher

from admins.models import SubjectAssignment
from subjects.models import Subject
from classes.models import Class
from students.models import Student

from attendance.models import AttendanceSession, Attendance


def teacher_dashboard(request):
    # Check whether a teacher is logged in.
    if 'teacher_user_id' not in request.session:
        return redirect('/api/teacher-login/')

    teacher_user_id = request.session['teacher_user_id']

    try:
        teacher = Teacher.objects.get(
            user_id=teacher_user_id
        )
    except Teacher.DoesNotExist:
        return redirect('/api/teacher-login/')

    assignments = SubjectAssignment.objects.filter(
        teacher_id=teacher.teacher_id
    )

    assignment_list = []

    for assignment in assignments:
        try:
            subject = Subject.objects.get(
                subject_id=assignment.subject_id
            )

            class_obj = Class.objects.get(
                class_id=assignment.class_id
            )

            assignment_list.append({
                'assignment_id': assignment.assignment_id,
                'subject_code': subject.subject_code,
                'subject_name': subject.subject_name,
                'class_id': assignment.class_id,
                'class_name': class_obj.class_name,
                'semester': assignment.semester,
                'academic_year': assignment.academic_year,
            })

        except (
            Subject.DoesNotExist,
            Class.DoesNotExist,
        ):
            continue

    return render(
        request,
        'teacher/dashboard.html',
        {
            'teacher': teacher,
            'assignments': assignment_list,
        }
    )


def teacher_attendance(request, session_id):
    # Check whether a teacher is logged in.
    if 'teacher_user_id' not in request.session:
        return redirect('/api/teacher-login/')

    teacher_user_id = request.session['teacher_user_id']

    try:
        teacher = Teacher.objects.get(
            user_id=teacher_user_id
        )
    except Teacher.DoesNotExist:
        return redirect('/api/teacher-login/')

    # Find the requested attendance session.
    try:
        session = AttendanceSession.objects.get(
            session_id=session_id
        )
    except AttendanceSession.DoesNotExist:
        return redirect('/teacher/dashboard/')

    # Verify that this session belongs to the logged-in teacher.
    try:
        assignment = SubjectAssignment.objects.get(
            assignment_id=session.assignment_id,
            teacher_id=teacher.teacher_id
        )
    except SubjectAssignment.DoesNotExist:
        return redirect('/teacher/dashboard/')

    # Get subject details.
    try:
        subject = Subject.objects.get(
            subject_id=assignment.subject_id
        )
    except Subject.DoesNotExist:
        return redirect('/teacher/dashboard/')

    # Retrieve ALL students belonging to the assigned class.
    students = Student.objects.filter(
        class_id=assignment.class_id
    ).order_by('student_id')

    # Retrieve attendance records for this session.
    attendance_records = Attendance.objects.filter(
        session_id=session.session_id
    ).order_by('-attendance_time')

    # Index attendance records by student ID.
    # Attendance.student_id is an integer, not a ForeignKey.
    attendance_by_student = {
        record.student_id: record
        for record in attendance_records
    }

    # Create a display row for every student in the class.
    # Students without a record will be displayed as Absent.
    attendance_rows = []

    for student in students:
        record = attendance_by_student.get(
            student.student_id
        )

        status = (
            record.status
            if record and record.status
            else 'Absent'
        )

        attendance_rows.append({
            'student': student,
            'record': record,
            'status': status,
        })

    # Count students whose status is Present.
    total_present = sum(
        1
        for row in attendance_rows
        if row['status'] == 'Present'
    )

    return render(
        request,
        'teacher/attendance.html',
        {
            'teacher': teacher,
            'session': session,
            'subject': subject,
            'attendance_rows': attendance_rows,
            'total_present': total_present,
        }
    )


def teacher_attendance_history(request):
    # Check whether a teacher is logged in.
    if 'teacher_user_id' not in request.session:
        return redirect('/api/teacher-login/')

    teacher_user_id = request.session['teacher_user_id']

    try:
        teacher = Teacher.objects.get(
            user_id=teacher_user_id
        )
    except Teacher.DoesNotExist:
        return redirect('/api/teacher-login/')

    assignments = SubjectAssignment.objects.filter(
        teacher_id=teacher.teacher_id
    )

    assignment_ids = list(
        assignments.values_list(
            'assignment_id',
            flat=True
        )
    )

    sessions = AttendanceSession.objects.filter(
        assignment_id__in=assignment_ids
    ).order_by('-start_time')

    history = []

    for session in sessions:
        try:
            assignment = SubjectAssignment.objects.get(
                assignment_id=session.assignment_id,
                teacher_id=teacher.teacher_id
            )

            subject = Subject.objects.get(
                subject_id=assignment.subject_id
            )

            class_obj = Class.objects.get(
                class_id=assignment.class_id
            )

            class_student_ids = Student.objects.filter(
                class_id=assignment.class_id
            ).values_list(
                'student_id',
                flat=True
            )

            total_present = Attendance.objects.filter(
                session_id=session.session_id,
                student_id__in=class_student_ids,
                status='Present'
            ).count()

            history.append({
                'session_id': session.session_id,
                'subject_code': subject.subject_code,
                'subject_name': subject.subject_name,
                'class_name': class_obj.class_name,
                'semester': assignment.semester,
                'academic_year': assignment.academic_year,
                'start_time': session.start_time,
                'end_time': session.end_time,
                'status': session.status,
                'total_present': total_present,
            })

        except (
            SubjectAssignment.DoesNotExist,
            Subject.DoesNotExist,
            Class.DoesNotExist,
        ):
            continue

    return render(
        request,
        'teacher/attendance_history.html',
        {
            'teacher': teacher,
            'history': history,
        }
    )


def teacher_attendance_export(request, session_id):
    # Require a logged-in teacher web session.
    if 'teacher_user_id' not in request.session:
        return redirect('/api/teacher-login/')

    teacher_user_id = request.session['teacher_user_id']

    try:
        teacher = Teacher.objects.get(
            user_id=teacher_user_id
        )
    except Teacher.DoesNotExist:
        return redirect('/api/teacher-login/')

    # Find the attendance session.
    try:
        session = AttendanceSession.objects.get(
            session_id=session_id
        )
    except AttendanceSession.DoesNotExist:
        return redirect('/teacher/dashboard/')

    # Ensure this session belongs to the logged-in teacher.
    try:
        assignment = SubjectAssignment.objects.get(
            assignment_id=session.assignment_id,
            teacher_id=teacher.teacher_id
        )
    except SubjectAssignment.DoesNotExist:
        return redirect('/teacher/dashboard/')

    # Get subject details.
    try:
        subject = Subject.objects.get(
            subject_id=assignment.subject_id
        )
    except Subject.DoesNotExist:
        return redirect('/teacher/dashboard/')

    # Create the CSV download response.
    response = HttpResponse(
        content_type='text/csv; charset=utf-8'
    )

    response['Content-Disposition'] = (
        f'attachment; filename="attendance_session_{session_id}.csv"'
    )

    # UTF-8 BOM supports Excel text display.
    response.write('\ufeff')

    writer = csv.writer(response)

    # CSV column headers.
    writer.writerow([
        'Session ID',
        'Assignment ID',
        'Subject Code',
        'Subject Name',
        'Student ID',
        'Student Name',
        'Attendance Date and Time',
        'Status',
        'Face Verified',
        'BLE Verified',
    ])

    # Get every student in the class, including absent students.
    students = Student.objects.filter(
        class_id=assignment.class_id
    ).order_by('student_id')

    # Get attendance records for this session.
    attendance_records = Attendance.objects.filter(
        session_id=session.session_id
    ).order_by('attendance_time')

    # Index attendance records by student ID.
    attendance_by_student = {
        record.student_id: record
        for record in attendance_records
    }

    # Write one CSV row for every student.
    for student in students:
        record = attendance_by_student.get(
            student.student_id
        )

        local_time = None

        if record and record.attendance_time:
            local_time = timezone.localtime(
                record.attendance_time
            )

        status = (
            record.status
            if record and record.status
            else 'Absent'
        )

        writer.writerow([
            session.session_id,
            assignment.assignment_id,
            subject.subject_code,
            subject.subject_name,
            student.student_id,
            student.full_name,
            (
                local_time.strftime('%Y-%m-%d %H:%M:%S')
                if local_time
                else ''
            ),
            status,
            (
                'Yes' if record.face_verified else 'No'
            ) if record else '',
            (
                'Yes' if record.ble_verified else 'No'
            ) if record else '',
        ])

    return response
