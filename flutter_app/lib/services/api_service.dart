import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';

import '../models/attendance_model.dart';
import '../models/student_model.dart';

class ApiService {
  // Django backend URL for testing on the same Wi-Fi network.
  // This is the computer's IP address, not the phone's localhost.
  static const String baseUrl = 'http://192.168.1.83:8000';

  // ============================================================
  // STUDENT LOGIN
  // ============================================================

  Future<Map<String, dynamic>> studentLogin({
    required String username,
    required String password,
  }) async {
    print('LOGIN API URL: $baseUrl/api/login/');

    try {
      final response = await http
          .post(
            Uri.parse('$baseUrl/api/login/'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'username': username, 'password': password}),
          )
          .timeout(const Duration(seconds: 15));

      print('LOGIN HTTP STATUS: ${response.statusCode}');
      print('LOGIN RESPONSE: ${response.body}');

      final dynamic decoded;
      try {
        decoded = jsonDecode(response.body);
      } on FormatException {
        throw Exception(
          'The server returned an invalid response '
          '(HTTP ${response.statusCode}).',
        );
      }

      if (response.statusCode == 200) {
        if (decoded is Map<String, dynamic>) {
          return decoded;
        }
        throw Exception('The server returned an unexpected response format.');
      }

      if (decoded is Map<String, dynamic>) {
        throw Exception(
          decoded['error']?.toString() ??
              decoded['detail']?.toString() ??
              'Login failed (HTTP ${response.statusCode}).',
        );
      }

      throw Exception('Login failed (HTTP ${response.statusCode}).');
    } on SocketException catch (e) {
      print('LOGIN SOCKET ERROR: $e');
      throw Exception(
        'Cannot reach the server at $baseUrl. '
        'Check the phone Wi-Fi connection and server address.',
      );
    } on HttpException catch (e) {
      print('LOGIN HTTP ERROR: $e');
      throw Exception('HTTP connection error: ${e.message}');
    } on HandshakeException catch (e) {
      print('LOGIN HANDSHAKE ERROR: $e');
      throw Exception('Secure connection error: ${e.message}');
    } on FormatException catch (e) {
      print('LOGIN FORMAT ERROR: $e');
      throw Exception('Invalid response received from the server.');
    } on Exception catch (e) {
      print('LOGIN ERROR: $e');
      rethrow;
    }
  }

  // ============================================================
  // GET ALL STUDENTS
  // ============================================================

  Future<List<StudentModel>> getStudents() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/api/students/'));

      if (response.statusCode == 200) {
        final List<dynamic> data = jsonDecode(response.body);
        return data.map((json) => StudentModel.fromJson(json)).toList();
      }

      throw Exception('Failed to load students (HTTP ${response.statusCode}).');
    } catch (e) {
      print('GET STUDENTS ERROR: $e');
      throw Exception('Could not load students: $e');
    }
  }

  // ============================================================
  // GET ONE STUDENT BY STUDENT ID
  // ============================================================

  Future<StudentModel> getStudentById({required int studentId}) async {
    try {
      final response = await http.get(
        Uri.parse('$baseUrl/api/students/$studentId/'),
      );

      if (response.statusCode == 200) {
        final data = jsonDecode(response.body);
        return StudentModel.fromJson(data);
      }

      throw Exception(
        'Failed to load student details (HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('GET STUDENT ERROR: $e');
      throw Exception('Could not load student details: $e');
    }
  }

  // ============================================================
  // MARK ATTENDANCE
  // ============================================================

  Future<Map<String, dynamic>> markAttendance({
    required int studentId,
    required String qrToken,
  }) async {
    try {
      final response = await http.post(
        Uri.parse('$baseUrl/api/attendance/mark/'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'student_id': studentId, 'qr_token': qrToken}),
      );

      final data = jsonDecode(response.body);

      if (response.statusCode == 201) {
        return Map<String, dynamic>.from(data);
      }

      throw Exception(
        data is Map<String, dynamic>
            ? data['error'] ?? 'Failed to mark attendance.'
            : 'Failed to mark attendance (HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('MARK ATTENDANCE ERROR: $e');
      throw Exception('Could not mark attendance: $e');
    }
  }

  // ============================================================
  // GET ATTENDANCE HISTORY
  // ============================================================

  Future<List<AttendanceModel>> getAttendanceHistory({
    required int studentId,
    required String accessToken,
  }) async {
    try {
      final response = await http.get(
        Uri.parse('$baseUrl/api/attendance/history/?student_id=$studentId'),
        headers: {'Authorization': 'Bearer $accessToken'},
      );

      if (response.statusCode == 200) {
        final List<dynamic> data = jsonDecode(response.body);
        return data.map((json) => AttendanceModel.fromJson(json)).toList();
      }

      throw Exception(
        'Failed to load attendance history '
        '(HTTP ${response.statusCode}): ${response.body}',
      );
    } catch (e) {
      print('ATTENDANCE HISTORY ERROR: $e');
      throw Exception('Could not load attendance history: $e');
    }
  }

  // ============================================================
  // FACE REGISTRATION
  // ============================================================

  Future<Map<String, dynamic>> registerFace({
    required File frontImage,
    required File leftImage,
    required File rightImage,
    required String accessToken,
  }) async {
    try {
      final request = http.MultipartRequest(
        'POST',
        Uri.parse('$baseUrl/api/attendance/face/register/'),
      );

      request.headers['Authorization'] = 'Bearer $accessToken';

      request.files.add(
        await http.MultipartFile.fromPath(
          'front_image',
          frontImage.path,
          contentType: MediaType('image', 'jpeg'),
        ),
      );

      request.files.add(
        await http.MultipartFile.fromPath(
          'left_image',
          leftImage.path,
          contentType: MediaType('image', 'jpeg'),
        ),
      );

      request.files.add(
        await http.MultipartFile.fromPath(
          'right_image',
          rightImage.path,
          contentType: MediaType('image', 'jpeg'),
        ),
      );

      final streamedResponse = await request.send();
      final response = await http.Response.fromStream(streamedResponse);
      final dynamic data = jsonDecode(response.body);

      if (response.statusCode == 201) {
        return Map<String, dynamic>.from(data);
      }

      print('FACE REGISTER STATUS: ${response.statusCode}');
      print('FACE REGISTER RESPONSE: $data');

      throw Exception(
        data is Map<String, dynamic>
            ? data['error'] ?? 'Face registration failed.'
            : 'Face registration failed (HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('FACE REGISTER ERROR: $e');
      throw Exception(e.toString().replaceFirst('Exception: ', ''));
    }
  }

  // ============================================================
  // CHECK FACE REGISTRATION STATUS
  // ============================================================

  Future<bool> isFaceRegistered({required String accessToken}) async {
    try {
      final response = await http.get(
        Uri.parse('$baseUrl/api/attendance/face/status/'),
        headers: {'Authorization': 'Bearer $accessToken'},
      );

      final data = jsonDecode(response.body);

      if (response.statusCode == 200) {
        return data['registered'] == true;
      }

      throw Exception(
        data is Map<String, dynamic>
            ? data['error'] ?? 'Could not check face registration.'
            : 'Could not check face registration '
                  '(HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('FACE STATUS ERROR: $e');
      throw Exception(e.toString().replaceFirst('Exception: ', ''));
    }
  }

  // ============================================================
  // CHECK DEVICE REGISTRATION STATUS
  // ============================================================

  Future<bool> isDeviceRegistered({required String accessToken}) async {
    try {
      final response = await http.get(
        Uri.parse('$baseUrl/api/attendance/device/status/'),
        headers: {'Authorization': 'Bearer $accessToken'},
      );

      final data = jsonDecode(response.body);

      if (response.statusCode == 200) {
        return data['registered'] == true;
      }

      throw Exception(
        data is Map<String, dynamic>
            ? data['error'] ?? 'Could not check device registration.'
            : 'Could not check device registration '
                  '(HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('DEVICE STATUS ERROR: $e');
      throw Exception(e.toString().replaceFirst('Exception: ', ''));
    }
  }

  // ============================================================
  // DEVICE REGISTRATION
  // ============================================================

  Future<Map<String, dynamic>> registerDevice({
    required String deviceUuid,
    required String deviceName,
    required String accessToken,
  }) async {
    try {
      final response = await http.post(
        Uri.parse('$baseUrl/api/attendance/device/register/'),
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer $accessToken',
        },
        body: jsonEncode({
          'device_uuid': deviceUuid,
          'device_name': deviceName,
        }),
      );

      final data = jsonDecode(response.body);

      if (response.statusCode == 201 || response.statusCode == 200) {
        return Map<String, dynamic>.from(data);
      }

      throw Exception(
        data is Map<String, dynamic>
            ? data['error'] ?? 'Device registration failed.'
            : 'Device registration failed (HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('DEVICE REGISTER ERROR: $e');
      throw Exception('Could not register device: $e');
    }
  }

  // ============================================================
  // CHANGE PASSWORD
  // ============================================================

  Future<Map<String, dynamic>> changePassword({
    required String newPassword,
    required String accessToken,
  }) async {
    try {
      final response = await http.post(
        Uri.parse('$baseUrl/api/change-password/'),
        headers: {
          'Content-Type': 'application/json',
          'Authorization': 'Bearer $accessToken',
        },
        body: jsonEncode({'new_password': newPassword}),
      );

      final data = jsonDecode(response.body);

      if (response.statusCode == 200) {
        return Map<String, dynamic>.from(data);
      }

      throw Exception(
        data is Map<String, dynamic>
            ? data['error'] ?? 'Password change failed.'
            : 'Password change failed (HTTP ${response.statusCode}).',
      );
    } catch (e) {
      print('CHANGE PASSWORD ERROR: $e');
      throw Exception('Could not change password: $e');
    }
  }
}
