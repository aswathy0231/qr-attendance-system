import base64
import secrets
import json
import os
import subprocess
import tempfile


from datetime import timedelta

from django.utils import timezone
from django.conf import settings
from django.core import signing

from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

import qrcode
from io import BytesIO

from .models import (
    AttendanceSession,
    Attendance,
    FaceRegistration,
    DeviceRegistration
)

from .serializers import AttendanceSessionSerializer

from admins.models import SubjectAssignment
from subjects.models import Subject
from teachers.models import Teacher
from students.models import Student

from accounts.permissions import IsStudent, IsTeacher

import csv
from django.http import HttpResponse


# ============================================================
# BLE COMMAND HELPER
# ============================================================

def send_ble_command(command):
    token = getattr(
        settings,
        "BLE_CONTROL_TOKEN",
        ""
    )

    base_url = getattr(
        settings,
        "BLE_CONTROL_URL",
        "http://127.0.0.1:8765"
    )

    if not token:
        return (
            False,
            "BLE control token is not configured."
        )

    if command not in ("start", "stop"):
        return (
            False,
            "Invalid BLE command."
        )

    def send_request():
        request = Request(
            f"{base_url}/{command}",
            data=b"",
            headers={
                "X-BLE-Token": token
            },
            method="POST"
        )

        with urlopen(
            request,
            timeout=3
        ) as response:

            if response.status == 200:
                return (
                    True,
                    None
                )

            return (
                False,
                f"BLE app returned HTTP {response.status}."
            )

    try:

        return send_request()

    except HTTPError as exc:

        return (
            False,
            f"BLE app returned HTTP {exc.code}."
        )

    except (
        URLError,
        TimeoutError,
        OSError
    ) as exc:

        # Only start the BLE application automatically
        # when the start command cannot reach it.
        if command != "start":

            return (
                False,
                f"Could not contact BLE app: {exc}"
            )

        ble_exe = getattr(
            settings,
            "BLE_CONTROL_EXE",
            None
        )

        if not ble_exe:

            return (
                False,
                "BLE executable path is not configured."
            )

        if not os.path.exists(ble_exe):

            return (
                False,
                f"BLE executable not found: {ble_exe}"
            )

        try:

            subprocess.Popen(
                [str(ble_exe)],
                env=os.environ.copy()
            )

        except OSError as launch_error:

            return (
                False,
                f"Could not launch BLE app: {launch_error}"
            )

        # Give the BLE application's HTTP server time
        # to start, then retry the command.
        import time

        for _ in range(10):

            time.sleep(0.5)

            try:

                return send_request()

            except (
                URLError,
                TimeoutError,
                OSError
            ):

                continue

            except HTTPError as retry_error:

                return (
                    False,
                    f"BLE app returned HTTP {retry_error.code}."
                )

        return (
            False,
            "BLE app started, but its command server did not become ready."
        )


# ============================================================
# SESSION EXPIRY HELPER
# ============================================================

def expire_session_if_needed(session):
    """
    Automatically change a running attendance session
    to Ended when its end time has been reached.
    """

    if (
        session.status == 'Running'
        and timezone.now() >= session.end_time
    ):
        session.status = 'Ended'

        session.save(
            update_fields=['status']
        )

        # Stop BLE when the backend detects session expiry.
        send_ble_command("stop")

        return True

    return False


# ============================================================
# CREATE ATTENDANCE SESSION
# ============================================================

class CreateAttendanceSessionView(APIView):

    def post(self, request):

        assignment_id = request.data.get('assignment_id')

        duration_minutes = request.data.get(
            'duration_minutes',
            10
        )

        # Check required data
        if not assignment_id:
            return Response(
                {
                    'error': 'assignment_id is required'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate duration
        try:
            duration_minutes = int(duration_minutes)

            if duration_minutes <= 0:
                raise ValueError

        except (ValueError, TypeError):

            return Response(
                {
                    'error': (
                        'duration_minutes must be '
                        'a positive number'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Create session times
        start_time = timezone.now()

        end_time = (
            start_time
            + timedelta(minutes=duration_minutes)
        )

        # Generate unique QR token
        qr_token = secrets.token_urlsafe(32)

        # Create attendance session
        session = AttendanceSession.objects.create(
            assignment_id=assignment_id,
            qr_token=qr_token,
            start_time=start_time,
            end_time=end_time,
            status='Running'
        )

        # Start BLE beacon
        ble_started, ble_error = send_ble_command("start")

        if not ble_started:

            session.status = 'Ended'
            session.end_time = timezone.now()
            session.save(
                update_fields=['status', 'end_time']
            )

            return Response(
                {
                    'error': 'Could not start BLE beacon',
                    'details': ble_error
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        return Response(
            AttendanceSessionSerializer(session).data,
            status=status.HTTP_201_CREATED
        )

# ============================================================
# VALIDATE QR SCAN
# ============================================================

class QRScanValidationView(APIView):
    permission_classes = [IsStudent]

    def post(self, request):
        # Identify the authenticated student.
        user_id = request.auth.get('user_id')

        if not user_id:
            return Response(
                {'error': 'User information not found'},
                status=status.HTTP_401_UNAUTHORIZED
            )

        try:
            student = Student.objects.get(user_id=user_id)
        except Student.DoesNotExist:
            return Response(
                {'error': 'Student record not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        qr_token = request.data.get('qr_token')

        if not qr_token:
            return Response(
                {'error': 'QR token is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate the token against the current QR and running session.
        try:
            session = AttendanceSession.objects.get(
                qr_token=qr_token,
                status='Running'
            )
        except AttendanceSession.DoesNotExist:
            return Response(
                {'error': 'Invalid or inactive QR code'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if expire_session_if_needed(session):
            return Response(
                {'error': 'Attendance session has expired'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Sign the validated scan so QR refreshes do not invalidate it.
        scan_proof = signing.dumps(
            {
                'student_id': student.student_id,
                'session_id': session.session_id,
                'qr_token': qr_token,
            },
            salt='attendance.qr_scan'
        )

        return Response(
            {
                'valid': True,
                'session_id': session.session_id,
                'scan_proof': scan_proof,
            },
            status=status.HTTP_200_OK
        )


# ============================================================
# REFRESH QR CODE
# ============================================================

class RefreshAttendanceQRView(APIView):

    def post(self, request, session_id):

        # Find the running attendance session
        try:
            session = AttendanceSession.objects.get(
                session_id=session_id,
                status='Running'
            )

        except AttendanceSession.DoesNotExist:

            return Response(
                {
                    'error': (
                        'Attendance session not found '
                        'or already ended'
                    )
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # Check whether the session has expired
        if expire_session_if_needed(session):

            return Response(
                {
                    'error': (
                        'Attendance session has expired'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Generate a new QR token
        new_qr_token = secrets.token_urlsafe(32)

        # Replace the old token
        session.qr_token = new_qr_token

        session.save(
            update_fields=['qr_token']
        )

        # Generate QR image
        qr = qrcode.make(new_qr_token)

        buffer = BytesIO()

        qr.save(
            buffer,
            format='PNG'
        )

        encoded_image = base64.b64encode(
            buffer.getvalue()
        ).decode('utf-8')

        qr_image = (
            f'data:image/png;base64,{encoded_image}'
        )

        return Response(
            {
                'session_id': session.session_id,
                'qr_token': session.qr_token,
                'qr_image': qr_image,
                'start_time': session.start_time,
                'end_time': session.end_time,
                'status': session.status,
            },
            status=status.HTTP_200_OK
        )


# ============================================================
# END ATTENDANCE SESSION
# ============================================================

class EndAttendanceSessionView(APIView):

    def post(self, request):

        session_id = request.data.get('session_id')

        # Check required data
        if not session_id:

            return Response(
                {
                    'error': 'session_id is required'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Find the session
        try:
            session = AttendanceSession.objects.get(
                session_id=session_id,
                status='Running'
            )

        except AttendanceSession.DoesNotExist:

            return Response(
                {
                    'error': (
                        'Attendance session not found '
                        'or already ended'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check if it has already expired
        if expire_session_if_needed(session):

            return Response(
                {
                    'error': (
                        'Attendance session has already expired'
                    ),
                    'session_id': session.session_id,
                    'status': session.status,
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # End the session manually
        session.status = 'Ended'
        session.end_time = timezone.now()

        session.save(
            update_fields=[
                'status',
                'end_time'
            ]
        )

        # Stop BLE advertising
        ble_stopped, ble_error = send_ble_command("stop")

        response_data = {
            'message': (
                'Attendance session ended successfully'
            ),
            'session_id': session.session_id,
            'status': session.status,
            'end_time': session.end_time,
            'ble_stopped': ble_stopped,
        }

        if not ble_stopped:
            response_data['warning'] = (
                'The session ended, but BLE could not be stopped. '
                'Please stop the beacon manually.'
            )

            response_data['ble_error'] = ble_error

        return Response(
            response_data,
            status=status.HTTP_200_OK
        )




# ============================================================
# MARK ATTENDANCE
# ============================================================

class MarkAttendanceView(APIView):

    def post(self, request):

        student_id = request.data.get('student_id')
        qr_token = request.data.get('qr_token')
        face_proof = request.data.get('face_proof')
        ble_verified = request.data.get('ble_verified', False)

        # Check required data
        if not student_id or not qr_token:
            return Response(
                {'error': 'student_id and qr_token are required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate student ID
        try:
            student_id = int(student_id)
            student = Student.objects.get(student_id=student_id)
        except (ValueError, TypeError):
            return Response(
                {'error': 'Invalid student ID'},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Student.DoesNotExist:
            return Response(
                {'error': 'Student not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Find the active attendance session
        # Validate the signed proof issued when the QR was scanned.
        scan_proof = request.data.get('scan_proof')

        if not scan_proof:
            return Response(
                {'error': 'QR scan validation proof is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            scan_data = signing.loads(
                scan_proof,
                salt='attendance.qr_scan',
                max_age=180
            )
        except signing.BadSignature:
            return Response(
                {'error': 'Invalid or expired QR scan proof'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Ensure the proof belongs to this student and scanned token.
        if (
            scan_data.get('student_id') != student_id
            or scan_data.get('qr_token') != qr_token
        ):
            return Response(
                {'error': 'QR scan proof is invalid for this student or token'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Find the active session by ID, not by its latest QR token.
        try:
            session = AttendanceSession.objects.get(
                session_id=scan_data.get('session_id'),
                status='Running'
            )
        except AttendanceSession.DoesNotExist:
            return Response(
                {'error': 'Attendance session is no longer active'},
                status=status.HTTP_400_BAD_REQUEST
            )


        # Check session expiry
        if expire_session_if_needed(session):
            return Response(
                {'error': 'QR code has expired'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Retrieve the assignment before creating attendance
        try:
            assignment = SubjectAssignment.objects.get(
                assignment_id=session.assignment_id
            )
        except SubjectAssignment.DoesNotExist:
            return Response(
                {'error': 'Subject assignment not found'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # Verify that the student belongs to the assigned class
        if student.class_id != assignment.class_id:
            return Response(
                {
                    'error': (
                        'Attendance denied: you are not enrolled '
                        'in the class assigned to this session.'
                    )
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Verify BLE
        if ble_verified is not True:
            return Response(
                {'error': 'Teacher BLE verification is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate face verification proof
        if not face_proof:
            return Response(
                {'error': 'Face verification is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            face_data = signing.loads(face_proof, max_age=120)
        except signing.BadSignature:
            return Response(
                {'error': 'Invalid or expired face verification'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if (
            face_data.get('student_id') != student_id
            or face_data.get('session_id') != session.session_id
            or face_data.get('qr_token') != qr_token
            or face_data.get('face_verified') is not True
        ):
            return Response(
                {'error': 'Face verification proof is invalid'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Prevent duplicate attendance
        already_marked = Attendance.objects.filter(
            session_id=session.session_id,
            student_id=student_id
        ).exists()

        if already_marked:
            return Response(
                {'error': 'Attendance already marked'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Retrieve subject information before creating attendance
        try:
            subject = Subject.objects.get(
                subject_id=assignment.subject_id
            )
        except Subject.DoesNotExist:
            return Response(
                {'error': 'Subject information not found'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        # Create attendance only after all validations pass
        attendance = Attendance.objects.create(
            session_id=session.session_id,
            student_id=student_id,
            attendance_time=timezone.now(),
            face_verified=True,
            ble_verified=True,
            status='Present'
        )

        local_attendance_time = timezone.localtime(
            attendance.attendance_time
        )

        return Response(
            {
                'message': 'Attendance marked successfully',
                'attendance_id': attendance.attendance_id,
                'student_id': attendance.student_id,
                'session_id': attendance.session_id,
                'status': attendance.status,
                'subject': subject.subject_name,
                'date': local_attendance_time.strftime('%d %B %Y'),
                'time': local_attendance_time.strftime('%I:%M %p'),
            },
            status=status.HTTP_201_CREATED
        )


# ============================================================
# STUDENT ATTENDANCE HISTORY
# ============================================================

class AttendanceHistoryView(APIView):
    permission_classes = [IsStudent]

    def get(self, request):

        # Resolve the student from the authenticated JWT
        user_id = request.auth.get('user_id') if request.auth else None

        if not user_id:
            return Response(
                {'error': 'Invalid authentication token'},
                status=status.HTTP_401_UNAUTHORIZED
            )

        try:
            student = Student.objects.get(user_id=user_id)
        except Student.DoesNotExist:
            return Response(
                {'error': 'Student record not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Get assignments for the student's current class
        assignments = SubjectAssignment.objects.filter(
            class_id=student.class_id
        )

        assignment_ids = list(
            assignments.values_list('assignment_id', flat=True)
        )

        # Only ended sessions are eligible for attendance history
        sessions = AttendanceSession.objects.filter(
            assignment_id__in=assignment_ids,
            status='Ended'
        ).order_by('-start_time')

        history = []

        for session in sessions:
            try:
                assignment = SubjectAssignment.objects.get(
                    assignment_id=session.assignment_id
                )
                subject = Subject.objects.get(
                    subject_id=assignment.subject_id
                )
                teacher = Teacher.objects.get(
                    teacher_id=assignment.teacher_id
                )
            except (
                SubjectAssignment.DoesNotExist,
                Subject.DoesNotExist,
                Teacher.DoesNotExist
            ):
                continue

            attendance = Attendance.objects.filter(
                session_id=session.session_id,
                student_id=student.student_id
            ).first()

            # Use session time for students who were absent
            local_session_time = timezone.localtime(session.start_time)

            history.append({
                'attendance_id': (
                    attendance.attendance_id if attendance else None
                ),
                'session_id': session.session_id,
                'subject': subject.subject_name,
                'professor': teacher.full_name,
                'date': local_session_time.strftime('%d %B %Y'),
                'time': (
                    timezone.localtime(
                        attendance.attendance_time
                    ).strftime('%I:%M %p')
                    if attendance and attendance.attendance_time
                    else local_session_time.strftime('%I:%M %p')
                ),
                'status': (
                    attendance.status
                    if attendance and attendance.status
                    else 'Absent'
                )
            })

        return Response(history, status=status.HTTP_200_OK)



# ============================================================
# TEACHER ATTENDANCE CSV EXPORT
# ============================================================


# ============================================================
# TEACHER ATTENDANCE CSV EXPORT
# ============================================================

class TeacherAttendanceCSVExportView(APIView):
    permission_classes = [IsTeacher]

    def get(self, request, teacher_id, session_id):

        # Identify the logged-in teacher from the JWT
        user_id = request.auth.get('user_id') if request.auth else None

        if not user_id:
            return Response(
                {'error': 'Invalid authentication token'},
                status=status.HTTP_401_UNAUTHORIZED
            )

        try:
            teacher = Teacher.objects.get(user_id=user_id)
        except Teacher.DoesNotExist:
            return Response(
                {'error': 'Teacher record not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Verify that the URL teacher ID matches the logged-in teacher
        if teacher.teacher_id != teacher_id:
            return Response(
                {'error': 'You are not authorized to export this attendance'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Find the attendance session
        try:
            session = AttendanceSession.objects.get(
                session_id=session_id
            )
        except AttendanceSession.DoesNotExist:
            return Response(
                {'error': 'Attendance session not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Verify that the session belongs to this teacher
        try:
            assignment = SubjectAssignment.objects.get(
                assignment_id=session.assignment_id,
                teacher_id=teacher.teacher_id
            )
        except SubjectAssignment.DoesNotExist:
            return Response(
                {
                    'error': (
                        'This attendance session does not '
                        'belong to this teacher'
                    )
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Get subject details
        try:
            subject = Subject.objects.get(
                subject_id=assignment.subject_id
            )
        except Subject.DoesNotExist:
            return Response(
                {'error': 'Subject not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Create CSV response
        response = HttpResponse(
            content_type='text/csv; charset=utf-8'
        )
        response['Content-Disposition'] = (
            f'attachment; filename="attendance_session_{session_id}.csv"'
        )

        # UTF-8 BOM helps Excel display text correctly
        response.write('\ufeff')

        writer = csv.writer(response)

        # Preserve the existing CSV columns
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
            'BLE Verified'
        ])

        # Fetch all students in the class assigned to this session
        students = Student.objects.filter(
            class_id=assignment.class_id
        ).order_by('student_id')

        # Fetch attendance records for this session
        attendance_records = Attendance.objects.filter(
            session_id=session.session_id
        )

        # Map each attendance record to its student
        attendance_by_student = {
            record.student_id: record
            for record in attendance_records
        }

        # Include every student, whether present or absent
        for student in students:
            attendance = attendance_by_student.get(student.student_id)

            local_time = None
            if attendance and attendance.attendance_time:
                local_time = timezone.localtime(
                    attendance.attendance_time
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
                    if local_time else ''
                ),
                'Present' if attendance else 'Absent',
                (
                    'Yes' if attendance.face_verified else 'No'
                ) if attendance else '',
                (
                    'Yes' if attendance.ble_verified else 'No'
                ) if attendance else ''
            ])

        return response


# ============================================================
# TEACHER ATTENDANCE DETAILS
# ============================================================

class TeacherAttendanceView(APIView):
    permission_classes = [IsTeacher]

    def get(self, request, teacher_id, session_id):

        # Identify the logged-in teacher from the JWT
        user_id = request.auth.get('user_id') if request.auth else None

        if not user_id:
            return Response(
                {'error': 'Invalid authentication token'},
                status=status.HTTP_401_UNAUTHORIZED
            )

        try:
            teacher = Teacher.objects.get(user_id=user_id)
        except Teacher.DoesNotExist:
            return Response(
                {'error': 'Teacher record not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # The URL teacher ID must match the logged-in teacher
        if teacher.teacher_id != teacher_id:
            return Response(
                {'error': 'You are not authorized to view this attendance'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Find the attendance session
        try:
            session = AttendanceSession.objects.get(
                session_id=session_id
            )
        except AttendanceSession.DoesNotExist:
            return Response(
                {'error': 'Attendance session not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Check whether the session has expired
        expire_session_if_needed(session)

        # Verify that the session belongs to this teacher
        try:
            assignment = SubjectAssignment.objects.get(
                assignment_id=session.assignment_id,
                teacher_id=teacher.teacher_id
            )
        except SubjectAssignment.DoesNotExist:
            return Response(
                {
                    'error': (
                        'This attendance session does not '
                        'belong to this teacher'
                    )
                },
                status=status.HTTP_403_FORBIDDEN
            )

        # Get subject details
        try:
            subject = Subject.objects.get(
                subject_id=assignment.subject_id
            )
        except Subject.DoesNotExist:
            return Response(
                {'error': 'Subject not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Get attendance records for this session
        attendance_records = Attendance.objects.filter(
            session_id=session.session_id
        ).order_by('attendance_time')

        attendance_list = []

        for attendance in attendance_records:
            try:
                student = Student.objects.get(
                    student_id=attendance.student_id
                )

                local_attendance_time = (
                    timezone.localtime(attendance.attendance_time)
                    if attendance.attendance_time
                    else None
                )

                attendance_list.append({
                    'attendance_id': attendance.attendance_id,
                    'student_id': student.student_id,
                    'student_name': student.full_name,
                    'attendance_time': (
                        local_attendance_time.strftime(
                            '%d %B %Y, %I:%M %p'
                        )
                        if local_attendance_time
                        else ''
                    ),
                    'face_verified': attendance.face_verified,
                    'ble_verified': attendance.ble_verified,
                    'status': attendance.status
                })

            except Student.DoesNotExist:
                continue

        return Response(
            {
                'session_id': session.session_id,
                'assignment_id': assignment.assignment_id,
                'subject_code': subject.subject_code,
                'subject_name': subject.subject_name,
                'session_status': session.status,
                'start_time': session.start_time,
                'end_time': session.end_time,
                'total_present': len(attendance_list),
                'attendance': attendance_list
            },
            status=status.HTTP_200_OK
        )



# ============================================================
# FACE REGISTRATION
# ============================================================

class FaceRegistrationView(APIView):

    permission_classes = [IsStudent]

    def post(self, request):

        # ----------------------------------------------------
        # Get the authenticated user's ID from JWT
        # ----------------------------------------------------

        user_id = request.auth.get('user_id')

        if not user_id:
            return Response(
                {'error': 'User information not found'},
                status=status.HTTP_401_UNAUTHORIZED
            )

        # ----------------------------------------------------
        # Find the student linked to this user
        # ----------------------------------------------------

        try:
            student = Student.objects.get(user_id=user_id)

        except Student.DoesNotExist:
            return Response(
                {'error': 'Student record not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # ----------------------------------------------------
        # Check whether a face is already registered
        # ----------------------------------------------------

        if FaceRegistration.objects.filter(
            student_id=student.student_id
        ).exists():
            return Response(
                {'error': 'Face is already registered'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # ----------------------------------------------------
        # Get the three uploaded images
        # ----------------------------------------------------

        front_image = request.FILES.get('front_image')
        left_image = request.FILES.get('left_image')
        right_image = request.FILES.get('right_image')

        if not front_image:
            return Response(
                {'error': 'Front face image is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not left_image:
            return Response(
                {'error': 'Left face image is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not right_image:
            return Response(
                {'error': 'Right face image is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # ----------------------------------------------------
        # Validate uploaded images
        # ----------------------------------------------------

        allowed_types = ['image/jpeg', 'image/png']

        images = {
            'front': front_image,
            'left': left_image,
            'right': right_image,
        }

        for view_name, image in images.items():

            if image.size > 5 * 1024 * 1024:
                return Response(
                    {
                        'error': (
                            f'{view_name.capitalize()} face image '
                            'must be less than 5 MB'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            if image.content_type not in allowed_types:
                return Response(
                    {
                        'error': (
                            f'{view_name.capitalize()} face image '
                            'must be JPEG or PNG'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        # ----------------------------------------------------
        # Locate face recognition scripts and Python environment
        # ----------------------------------------------------

        backend_directory = os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))
        )

        face_python = os.path.join(
            backend_directory,
            'face_env',
            'Scripts',
            'python.exe'
        )

        face_encoder_script = os.path.join(
            backend_directory,
            'attendance',
            'face_encoder.py'
        )

        face_duplicate_checker_script = os.path.join(
            backend_directory,
            'attendance',
            'face_duplicate_checker.py'
        )

        # ----------------------------------------------------
        # Check required files
        # ----------------------------------------------------

        if not os.path.exists(face_python):
            return Response(
                {'error': 'Face recognition environment was not found'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        if not os.path.exists(face_encoder_script):
            return Response(
                {'error': 'Face encoder script was not found'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        if not os.path.exists(face_duplicate_checker_script):
            return Response(
                {'error': 'Face duplicate checker script was not found'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        temporary_files = []

        try:

            encodings = {}

            # ------------------------------------------------
            # Generate encodings for all three face views
            # ------------------------------------------------

            for view_name, image in images.items():

                temporary_file = tempfile.NamedTemporaryFile(
                    delete=False,
                    suffix='.jpg'
                )

                temporary_image_path = temporary_file.name
                temporary_files.append(temporary_image_path)

                try:
                    for chunk in image.chunks():
                        temporary_file.write(chunk)
                finally:
                    temporary_file.close()

                print(
                    f'PROCESSING {view_name.upper()} FACE: '
                    f'{temporary_image_path}'
                )

                # --------------------------------------------
                # Run the face encoder
                # --------------------------------------------

                result = subprocess.run(
                    [
                        face_python,
                        face_encoder_script,
                        temporary_image_path
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    universal_newlines=True,
                    timeout=30
                )

                if result.returncode != 0:
                    print(
                        f'FACE ENCODER ERROR ({view_name}): '
                        f'{result.stderr}'
                    )

                    return Response(
                        {
                            'error': (
                                f'{view_name.capitalize()} face '
                                'processing failed'
                            )
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

                output = result.stdout.strip()

                if not output:
                    return Response(
                        {
                            'error': (
                                f'No response from face recognition '
                                f'service for {view_name} face'
                            )
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

                # --------------------------------------------
                # Parse encoder output
                # --------------------------------------------

                try:
                    face_result = json.loads(output)

                except json.JSONDecodeError:
                    print(
                        f'INVALID FACE ENCODER OUTPUT '
                        f'({view_name}): {output}'
                    )

                    return Response(
                        {
                            'error': (
                                f'Invalid response from face '
                                f'recognition service for {view_name} face'
                            )
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

                if not face_result.get('success'):
                    face_error = face_result.get(
                        'error',
                        'Face could not be processed'
                    )

                    return Response(
                        {
                            'error': (
                                f'{view_name.capitalize()} face: '
                                f'{face_error}'
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                encoding = face_result.get('encoding')

                # --------------------------------------------
                # Validate the 128-dimensional encoding
                # --------------------------------------------

                if (
                    not isinstance(encoding, list)
                    or len(encoding) != 128
                    or any(
                        not isinstance(value, (int, float))
                        or isinstance(value, bool)
                        for value in encoding
                    )
                ):
                    return Response(
                        {
                            'error': (
                                f'Invalid {view_name} face encoding'
                            )
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

                encodings[view_name] = encoding

            # ------------------------------------------------
            # Prepare existing registrations for comparison
            # ------------------------------------------------
            # Exclude the current student. Only other students'
            # registrations are checked for duplicate faces.
            # ------------------------------------------------

            existing_rows = FaceRegistration.objects.exclude(
                student_id=student.student_id
            ).values(
                'student_id',
                'face_data'
            )

            existing_registrations = []

            for row in existing_rows:

                try:
                    stored_encodings = json.loads(row['face_data'])

                except (json.JSONDecodeError, TypeError):
                    print(
                        'INVALID STORED FACE DATA for student '
                        f'{row["student_id"]}'
                    )

                    return Response(
                        {
                            'error': (
                                'An existing face registration could '
                                'not be validated. Please contact '
                                'the administrator.'
                            )
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

                if not isinstance(stored_encodings, dict):
                    return Response(
                        {
                            'error': (
                                'An existing face registration has '
                                'an invalid format.'
                            )
                        },
                        status=status.HTTP_500_INTERNAL_SERVER_ERROR
                    )

                for view_name in ('front', 'left', 'right'):

                    stored_encoding = stored_encodings.get(view_name)

                    if (
                        not isinstance(stored_encoding, list)
                        or len(stored_encoding) != 128
                        or any(
                            not isinstance(value, (int, float))
                            or isinstance(value, bool)
                            for value in stored_encoding
                        )
                    ):
                        print(
                            'INVALID STORED FACE ENCODING for student '
                            f'{row["student_id"]}, view {view_name}'
                        )

                        return Response(
                            {
                                'error': (
                                    'An existing face registration has '
                                    'an invalid encoding. Please contact '
                                    'the administrator.'
                                )
                            },
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR
                        )

                existing_registrations.append(
                    {
                        'student_id': row['student_id'],
                        'encodings': stored_encodings
                    }
                )

            # ------------------------------------------------
            # Check whether this face belongs to another student
            # ------------------------------------------------

            duplicate_payload = {
                'new_encodings': encodings,
                'existing_registrations': existing_registrations
            }

            duplicate_result = subprocess.run(
                [
                    face_python,
                    face_duplicate_checker_script
                ],
                input=json.dumps(duplicate_payload),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=30
            )

            if duplicate_result.returncode != 0:
                print(
                    'FACE DUPLICATE CHECKER ERROR: '
                    f'{duplicate_result.stderr}'
                )

                return Response(
                    {
                        'error': (
                            'Face duplicate checking failed. '
                            'Registration was not completed.'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            duplicate_output = duplicate_result.stdout.strip()

            try:
                duplicate_data = json.loads(duplicate_output)

            except json.JSONDecodeError:
                print(
                    'INVALID DUPLICATE CHECKER OUTPUT: '
                    f'{duplicate_output}'
                )

                return Response(
                    {
                        'error': (
                            'Invalid response from face duplicate '
                            'checker. Registration was not completed.'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            if duplicate_data.get('error'):
                print(
                    'FACE DUPLICATE CHECKER REPORTED ERROR: '
                    f'{duplicate_data["error"]}'
                )

                return Response(
                    {
                        'error': (
                            'Face duplicate checking failed. '
                            'Registration was not completed.'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            if duplicate_data.get('duplicate') is True:
                return Response(
                    {
                        'error': (
                            'This face appears to be registered to '
                            'another student. If you believe this is '
                            'an error, please contact the administrator.'
                        )
                    },
                    status=status.HTTP_409_CONFLICT
                )

            if duplicate_data.get('duplicate') is not False:
                return Response(
                    {
                        'error': (
                            'The duplicate checker returned an '
                            'unexpected result. Registration was '
                            'not completed.'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            # ------------------------------------------------
            # Save the three encodings only after the check passes
            # ------------------------------------------------

            face_data = json.dumps(
                {
                    'front': encodings['front'],
                    'left': encodings['left'],
                    'right': encodings['right'],
                }
            )

            face_registration = FaceRegistration.objects.create(
                student_id=student.student_id,
                face_data=face_data,
                registered_at=timezone.now()
            )

            # ------------------------------------------------
            # Successful registration
            # ------------------------------------------------

            return Response(
                {
                    'message': (
                        'Face registration completed successfully'
                    ),
                    'face_id': face_registration.face_id,
                    'student_id': student.student_id,
                    'views_registered': [
                        'front',
                        'left',
                        'right',
                    ],
                },
                status=status.HTTP_201_CREATED
            )

        except subprocess.TimeoutExpired:
            return Response(
                {
                    'error': 'Face processing timed out'
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        except Exception as e:
            print(f'FACE REGISTRATION ERROR: {e}')

            return Response(
                {
                    'error': (
                        'An error occurred during face registration'
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        finally:

            # ------------------------------------------------
            # Remove all temporary images
            # ------------------------------------------------

            for temporary_image_path in temporary_files:

                if os.path.exists(temporary_image_path):
                    try:
                        os.remove(temporary_image_path)

                    except OSError:
                        pass

    


# ============================================================
# FACE VERIFICATION
# ============================================================

class FaceRegistrationStatusView(APIView):

    permission_classes = [IsStudent]

    def get(self, request):

        # ----------------------------------------------------
        # Get authenticated user's ID from JWT
        # ----------------------------------------------------

        user_id = request.auth.get('user_id')

        if not user_id:
            return Response(
                {
                    'error': 'User information not found'
                },
                status=status.HTTP_401_UNAUTHORIZED
            )

        # ----------------------------------------------------
        # Find the student linked to this user
        # ----------------------------------------------------

        try:
            student = Student.objects.get(
                user_id=user_id
            )

        except Student.DoesNotExist:
            return Response(
                {
                    'error': 'Student record not found'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # ----------------------------------------------------
        # Check face registration
        # ----------------------------------------------------

        registered = FaceRegistration.objects.filter(
            student_id=student.student_id
        ).exists()

        return Response(
            {
                'registered': registered,
                'student_id': student.student_id,
            },
            status=status.HTTP_200_OK
        )

class FaceVerificationView(APIView):

    permission_classes = [IsStudent]

    def post(self, request):

        # ----------------------------------------------------
        # Get the authenticated user's ID from JWT
        # ----------------------------------------------------

        user_id = request.auth.get('user_id')

        if not user_id:

            return Response(
                {
                    'error': 'User information not found'
                },
                status=status.HTTP_401_UNAUTHORIZED
            )

        # ----------------------------------------------------
        # Find the authenticated student
        # ----------------------------------------------------

        try:

            student = Student.objects.get(
                user_id=user_id
            )

        except Student.DoesNotExist:

            return Response(
                {
                    'error': 'Student record not found'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # ----------------------------------------------------
        # Get attendance QR token
        # ----------------------------------------------------
        # Get the signed proof created when the QR was scanned.
        scan_proof = request.data.get('scan_proof')

        if not scan_proof:
            return Response(
                {'error': 'QR scan validation proof is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate the signed proof.
        try:
            scan_data = signing.loads(
                scan_proof,
                salt='attendance.qr_scan',
                max_age=180
            )
        except signing.BadSignature:
            return Response(
                {'error': 'Invalid or expired QR scan proof'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Ensure the proof belongs to the authenticated student.
        if scan_data.get('student_id') != student.student_id:
            return Response(
                {'error': 'QR scan proof does not belong to this student'},
                status=status.HTTP_403_FORBIDDEN
            )

        qr_token = scan_data.get('qr_token')
        session_id = scan_data.get('session_id')

        # Find the session without requiring the old token to be current.
        try:
            session = AttendanceSession.objects.get(
                session_id=session_id,
                status='Running'
            )
        except AttendanceSession.DoesNotExist:
            return Response(
                {'error': 'Attendance session is no longer active'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # The attendance session must still be within its time limit.
        if expire_session_if_needed(session):
            return Response(
                {'error': 'Attendance session has expired'},
                status=status.HTTP_400_BAD_REQUEST
            )


        # ----------------------------------------------------
        # Get live face image
        # ----------------------------------------------------

        live_image = request.FILES.get(
            'live_image'
        )

        if not live_image:

            return Response(
                {
                    'error': 'Live face image is required'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ----------------------------------------------------
        # Find registered face
        # ----------------------------------------------------

        try:

            face_registration = FaceRegistration.objects.get(
                student_id=student.student_id
            )

        except FaceRegistration.DoesNotExist:

            return Response(
                {
                    'error': (
                        'Face is not registered for '
                        'this student'
                    )
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # ----------------------------------------------------
        # Validate uploaded image
        # ----------------------------------------------------

        allowed_types = [
            'image/jpeg',
            'image/png'
        ]

        if live_image.size > 5 * 1024 * 1024:

            return Response(
                {
                    'error': (
                        'Face image must be less than 5 MB'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        if live_image.content_type not in allowed_types:

            return Response(
                {
                    'error': (
                        'Face image must be JPEG or PNG'
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ----------------------------------------------------
        # Locate face recognition environment
        # ----------------------------------------------------

        backend_directory = os.path.dirname(
            os.path.dirname(
                os.path.abspath(__file__)
            )
        )

        face_python = os.path.join(
            backend_directory,
            'face_env',
            'Scripts',
            'python.exe'
        )

        face_verifier_script = os.path.join(
            backend_directory,
            'attendance',
            'face_verifier.py'
        )

        if not os.path.exists(face_python):

            return Response(
                {
                    'error': (
                        'Face recognition environment '
                        'was not found'
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        if not os.path.exists(face_verifier_script):

            return Response(
                {
                    'error': (
                        'Face verifier script was not found'
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        temporary_image_path = None

        try:

            # ------------------------------------------------
            # Save uploaded image temporarily
            # ------------------------------------------------

            temporary_file = tempfile.NamedTemporaryFile(
                delete=False,
                suffix='.jpg'
            )

            temporary_image_path = temporary_file.name

            for chunk in live_image.chunks():

                temporary_file.write(chunk)

            temporary_file.close()

            # ------------------------------------------------
            # Load registered face data
            # ------------------------------------------------

            try:

                registered_encodings = json.loads(
                    face_registration.face_data
                )

            except json.JSONDecodeError:

                return Response(
                    {
                        'error': (
                            'Invalid registered face data'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            # ------------------------------------------------
            # Run face verifier
            # ------------------------------------------------

            result = subprocess.run(
                [
                    face_python,
                    face_verifier_script,
                    temporary_image_path,
                    json.dumps(registered_encodings)
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                universal_newlines=True,
                timeout=30
            )

            # ------------------------------------------------
            # Check verifier process
            # ------------------------------------------------

            if result.returncode != 0:

                print(
                    'FACE VERIFIER ERROR:',
                    result.stderr
                )

                return Response(
                    {
                        'error': (
                            'Face verification failed'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            output = result.stdout.strip()

            if not output:

                return Response(
                    {
                        'error': (
                            'No response from face '
                            'verification service'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            # ------------------------------------------------
            # Convert verifier output to JSON
            # ------------------------------------------------

            try:

                verification_result = json.loads(
                    output
                )

            except json.JSONDecodeError:

                print(
                    'INVALID FACE VERIFIER OUTPUT:',
                    output
                )

                return Response(
                    {
                        'error': (
                            'Invalid response from face '
                            'verification service'
                        )
                    },
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            # ------------------------------------------------
            # Check verification result
            # ------------------------------------------------

            if not verification_result.get(
                'success'
            ):

                return Response(
                    {
                        'verified': False,
                        'error': verification_result.get(
                            'error',
                            'Face could not be verified'
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # ------------------------------------------------
            # Return verification result
            # ------------------------------------------------

            verified = verification_result.get(
                'verified',
                False
            )

            response_data = {
                'verified': verified,

                'matched_view':
                    verification_result.get(
                        'matched_view'
                    ),

                'distance':
                    verification_result.get(
                        'distance'
                    ),

                'tolerance':
                    verification_result.get(
                        'tolerance'
                    ),
            }

            # ------------------------------------------------
            # Create signed face verification proof
            # ------------------------------------------------

            if verified:

                response_data['face_proof'] = signing.dumps(
                    {
                        'student_id': student.student_id,
                        'session_id': session.session_id,
                        'qr_token': qr_token,
                        'face_verified': True,
                    }
                )

            return Response(
                response_data,
                status=status.HTTP_200_OK
            )

        except subprocess.TimeoutExpired:

            return Response(
                {
                    'error': (
                        'Face verification timed out'
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        except Exception as e:

            print(
                'FACE VERIFICATION ERROR:',
                e
            )

            return Response(
                {
                    'error': (
                        'An error occurred during '
                        'face verification'
                    )
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        finally:

            # ------------------------------------------------
            # Remove temporary image
            # ------------------------------------------------

            if (
                temporary_image_path
                and os.path.exists(
                    temporary_image_path
                )
            ):

                try:

                    os.remove(
                        temporary_image_path
                    )

                except OSError:

                    pass


# ============================================================
# DEVICE REGISTRATION
# ============================================================

class DeviceRegistrationStatusView(APIView):

    permission_classes = [IsStudent]

    def get(self, request):

        user_id = request.auth.get('user_id')

        if not user_id:
            return Response(
                {
                    'error': 'User information not found'
                },
                status=status.HTTP_401_UNAUTHORIZED
            )

        try:
            student = Student.objects.get(
                user_id=user_id
            )

        except Student.DoesNotExist:
            return Response(
                {
                    'error': 'Student record not found'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        registered = DeviceRegistration.objects.filter(
            student_id=student.student_id
        ).exists()

        return Response(
            {
                'registered': registered,
                'student_id': student.student_id,
            },
            status=status.HTTP_200_OK
        )

class DeviceRegistrationView(APIView):

    permission_classes = [IsStudent]

    def post(self, request):

        user_id = request.auth.get('user_id')

        try:

            student = Student.objects.get(
                user_id=user_id
            )

        except Student.DoesNotExist:

            return Response(
                {
                    'error': 'Student not found'
                },
                status=status.HTTP_404_NOT_FOUND
            )

        device_uuid = request.data.get(
            'device_uuid'
        )

        device_name = request.data.get(
            'device_name'
        )

        if not device_uuid:

            return Response(
                {
                    'error': 'device_uuid is required'
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # ----------------------------------------------------
        # Check whether this student already has a device
        # ----------------------------------------------------

        existing_registration = (
            DeviceRegistration.objects.filter(
                student_id=student.student_id
            ).first()
        )

        if existing_registration:

            # Same student + same device
            if (
                existing_registration.device_uuid
                == device_uuid
            ):

                return Response(
                    {
                        'message':
                            'Device is already registered',

                        'device_registration_id':
                            existing_registration
                            .device_registration_id,

                        'student_id':
                            existing_registration
                            .student_id,

                        'device_uuid':
                            existing_registration
                            .device_uuid,

                        'device_name':
                            existing_registration
                            .device_name,

                        'registered_at':
                            existing_registration
                            .registered_at,
                    },
                    status=status.HTTP_200_OK
                )

            # Same student trying another device
            return Response(
                {
                    'error':
                        'This student already has a '
                        'registered device'
                },
                status=status.HTTP_409_CONFLICT
            )

        # ----------------------------------------------------
        # Check whether this device belongs to another student
        # ----------------------------------------------------

        device_already_registered = (
            DeviceRegistration.objects.filter(
                device_uuid=device_uuid
            ).first()
        )

        if device_already_registered:

            return Response(
                {
                    'error':
                        'This device is already registered '
                        'to another student'
                },
                status=status.HTTP_409_CONFLICT
            )

        # ----------------------------------------------------
        # Register new device
        # ----------------------------------------------------

        device_registration = (
            DeviceRegistration.objects.create(
                student_id=student.student_id,
                device_uuid=device_uuid,
                device_name=device_name,
                registered_at=timezone.now()
            )
        )

        return Response(
            {
                'message':
                    'Device registered successfully',

                'device_registration_id':
                    device_registration
                    .device_registration_id,

                'student_id':
                    device_registration
                    .student_id,

                'device_uuid':
                    device_registration
                    .device_uuid,

                'device_name':
                    device_registration
                    .device_name,

                'registered_at':
                    device_registration
                    .registered_at,
            },
            status=status.HTTP_201_CREATED
        )
