#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int64_t advise_image_file(const char *directory, const char *name, int64_t max_bytes) {
    if (strlen(name) != 66 || strspn(name, "0123456789abcdef") != 64 || strcmp(name + 64, ".1") != 0) return 0;

    int dir = open(directory, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (dir < 0) return 0;
    int file = openat(dir, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    close(dir);
    if (file < 0) return 0;

    struct stat info;
    int64_t advised = 0;
    if (fstat(file, &info) == 0 && S_ISREG(info.st_mode) && info.st_uid == geteuid() &&
        info.st_nlink == 1 && info.st_size > 0 && info.st_size <= 16 * 1024 * 1024 &&
        info.st_size <= max_bytes && posix_fadvise(file, 0, info.st_size, POSIX_FADV_DONTNEED) == 0) {
        advised = info.st_size;
    }
    close(file);
    return advised;
}

#ifdef __ANDROID__
#include <jni.h>

JNIEXPORT jlong JNICALL Java_com_droiddeck_launcher_session_OlrFileCache_advise(
    JNIEnv *env, jobject self, jstring directory, jstring filename, jlong max_bytes
) {
    (void)self;
    const char *path = (*env)->GetStringUTFChars(env, directory, NULL);
    if (!path) return 0;
    const char *name = (*env)->GetStringUTFChars(env, filename, NULL);
    int64_t result = name ? advise_image_file(path, name, max_bytes) : 0;
    if (name) (*env)->ReleaseStringUTFChars(env, filename, name);
    (*env)->ReleaseStringUTFChars(env, directory, path);
    return result;
}
#endif
