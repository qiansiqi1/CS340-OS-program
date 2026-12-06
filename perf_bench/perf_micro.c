#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

// 参考ASan论文性能测试：大量小内存分配/释放
#define ALLOC_COUNT 1000000
#define BLOCK_SIZE 256

// Read at the end, after free(), matching the paper's termination-time scope.
// VmPeak/VmHWM retain lifetime high-water marks even after objects are freed.
static int report_memory(void) {
    FILE *status = fopen("/proc/self/status", "r");
    if (!status) {
        perror("/proc/self/status");
        return 1;
    }
    char line[512];
    int found = 0;
    while (fgets(line, sizeof(line), status)) {
        if (strncmp(line, "VmPeak:", 7) == 0 ||
            strncmp(line, "VmHWM:", 6) == 0 ||
            strncmp(line, "VmStk:", 6) == 0) {
            fputs(line, stdout);
            found++;
        }
    }
    int failed = ferror(status);
    fclose(status);
    return failed || found != 3;
}

int main(int argc, char **argv) {
    int resource_metrics = argc == 2 && strcmp(argv[1], "--resource-metrics") == 0;
    if (argc != 1 && !resource_metrics) {
        fprintf(stderr, "Usage: %s [--resource-metrics]\n", argv[0]);
        return 1;
    }
    void **ptrs = (void**)malloc(sizeof(void*) * ALLOC_COUNT);
    if (!ptrs) {
        fprintf(stderr,"malloc ptrs failed\n");
        return 1;
    }

    // 循环分配
    for (int i = 0; i < ALLOC_COUNT; i++) {
        ptrs[i] = malloc(BLOCK_SIZE);
        if(ptrs[i]==NULL){
            fprintf(stderr,"malloc block fail at %d\n",i);
            return 1;
        }
        // 简单写内存，防止编译器优化消除分配
        uint8_t *p = (uint8_t*)ptrs[i];
        p[0] = (uint8_t)(i & 0xff);
        p[BLOCK_SIZE-1] = (uint8_t)((i>>8)&0xff);
    }

    // 循环释放
    for (int i = 0; i < ALLOC_COUNT; i++) {
        free(ptrs[i]);
    }

    free(ptrs);
    return resource_metrics ? report_memory() : 0;
}
