#define UNICODE
#define _UNICODE

#include <windows.h>
#include <wchar.h>

#define APP_TITLE L"OOTP 27 Milestone Tracker"
#define MAX_BUFFER 32768

static BOOL file_exists(const wchar_t *path) {
    DWORD attributes = GetFileAttributesW(path);
    return attributes != INVALID_FILE_ATTRIBUTES &&
           (attributes & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

static BOOL get_self_exe_and_dir(
    wchar_t *exe_buffer,
    DWORD exe_capacity,
    wchar_t *dir_buffer,
    DWORD dir_capacity
) {
    DWORD length = GetModuleFileNameW(NULL, exe_buffer, exe_capacity);
    if (length == 0 || length >= exe_capacity) {
        return FALSE;
    }
    if (wcscpy_s(dir_buffer, dir_capacity, exe_buffer) != 0) {
        return FALSE;
    }

    for (DWORD i = length; i > 0; --i) {
        if (dir_buffer[i - 1] == L'\\' || dir_buffer[i - 1] == L'/') {
            dir_buffer[i - 1] = L'\0';
            return TRUE;
        }
    }
    return FALSE;
}

static BOOL join_path(
    wchar_t *output,
    size_t output_count,
    const wchar_t *base,
    const wchar_t *suffix
) {
    return swprintf_s(output, output_count, L"%s\\%s", base, suffix) > 0;
}

static BOOL find_windowed_python(
    const wchar_t *repo_dir,
    wchar_t *output,
    DWORD output_count
) {
    wchar_t local_python[MAX_BUFFER];
    if (join_path(
            local_python,
            _countof(local_python),
            repo_dir,
            L".venv\\Scripts\\pythonw.exe") &&
        file_exists(local_python)) {
        return wcscpy_s(output, output_count, local_python) == 0;
    }

    DWORD found = SearchPathW(NULL, L"pythonw.exe", NULL, output_count, output, NULL);
    if (found > 0 && found < output_count) {
        return TRUE;
    }

    found = SearchPathW(NULL, L"pyw.exe", NULL, output_count, output, NULL);
    return found > 0 && found < output_count;
}

static void show_launch_error(const wchar_t *message) {
    MessageBoxW(NULL, message, APP_TITLE, MB_OK | MB_ICONERROR);
}

int WINAPI wWinMain(
    HINSTANCE instance,
    HINSTANCE previous_instance,
    PWSTR command_line,
    int show_command
) {
    (void)instance;
    (void)previous_instance;
    (void)show_command;

    if (command_line != NULL && wcsstr(command_line, L"--self-test") != NULL) {
        return 0;
    }

    wchar_t self_exe[MAX_BUFFER];
    wchar_t repo_dir[MAX_BUFFER];
    if (!get_self_exe_and_dir(self_exe, _countof(self_exe), repo_dir, _countof(repo_dir))) {
        show_launch_error(L"Could not locate the Milestone Tracker folder.");
        return 1;
    }

    wchar_t script[MAX_BUFFER];
    if (!join_path(script, _countof(script), repo_dir, L"launcher.pyw") ||
        !file_exists(script)) {
        show_launch_error(
            L"launcher.pyw was not found next to Milestone Tracker.exe.\n\n"
            L"You can use start_tracker.bat for diagnostics."
        );
        return 2;
    }

    wchar_t python[MAX_BUFFER];
    if (!find_windowed_python(repo_dir, python, _countof(python))) {
        show_launch_error(
            L"Python windowed launcher (pythonw.exe / pyw.exe) was not found.\n\n"
            L"Please install Python 3.10+ or run start_tracker.bat for diagnostics."
        );
        return 3;
    }

    // Export our own EXE path so in-app auto-update restarts relaunch this native EXE
    SetEnvironmentVariableW(L"OOTP_TRACKER_LAUNCHER_EXE", self_exe);

    wchar_t process_command[MAX_BUFFER * 2];
    if (swprintf_s(
            process_command,
            _countof(process_command),
            L"\"%s\" \"%s\"",
            python,
            script) <= 0) {
        show_launch_error(L"Could not prepare the Milestone Tracker launch command.");
        return 4;
    }

    STARTUPINFOW startup_info;
    PROCESS_INFORMATION process_info;
    ZeroMemory(&startup_info, sizeof(startup_info));
    ZeroMemory(&process_info, sizeof(process_info));
    startup_info.cb = sizeof(startup_info);

    BOOL started = CreateProcessW(
        python,
        process_command,
        NULL,
        NULL,
        FALSE,
        CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        NULL,
        repo_dir,
        &startup_info,
        &process_info
    );

    if (!started) {
        show_launch_error(
            L"Milestone Tracker launcher could not be started.\n\n"
            L"Run start_tracker.bat for diagnostics."
        );
        return 5;
    }

    CloseHandle(process_info.hThread);
    CloseHandle(process_info.hProcess);
    return 0;
}
