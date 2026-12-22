// System V helpers that cannot be written in C on a Windows target.
.intel_syntax noprefix
.text

// SYSV_VARIADIC name, nfixed, impl
// SysV variadic entry: spills the argument registers into a reg_save_area, builds a SysV va_list and
// calls impl(fixed_args..., sysv_va*), where impl is a SYSV C function.
.macro SYSV_VARIADIC name, nfixed, impl
.globl \name
.p2align 4
\name:
    push rbp
    mov rbp, rsp
    sub rsp, 208                    // 176 reg save area + 24 va struct + 8 pad (keeps 16-byte alignment)
    mov [rsp+0], rdi
    mov [rsp+8], rsi
    mov [rsp+16], rdx
    mov [rsp+24], rcx
    mov [rsp+32], r8
    mov [rsp+40], r9
    movaps [rsp+48], xmm0
    movaps [rsp+64], xmm1
    movaps [rsp+80], xmm2
    movaps [rsp+96], xmm3
    movaps [rsp+112], xmm4
    movaps [rsp+128], xmm5
    movaps [rsp+144], xmm6
    movaps [rsp+160], xmm7
    lea r10, [rsp+176]
    mov dword ptr [r10], \nfixed*8  // gp_offset: skip the fixed integer arguments
    mov dword ptr [r10+4], 48       // fp_offset: no fixed floating-point arguments
    lea rax, [rbp+16]
    mov [r10+8], rax                // overflow_arg_area: first stack argument
    mov [r10+16], rsp               // reg_save_area
  .if \nfixed == 1
    mov rsi, r10
  .elseif \nfixed == 2
    mov rdx, r10
  .elseif \nfixed == 3
    mov rcx, r10
  .elseif \nfixed == 4
    mov r8, r10
  .endif
    call \impl
    leave
    ret
.endm

SYSV_VARIADIC sh_printf,             1, shv_printf
SYSV_VARIADIC sh_fprintf,            2, shv_fprintf
SYSV_VARIADIC sh_sprintf,            2, shv_sprintf
SYSV_VARIADIC sh_snprintf,           3, shv_snprintf
SYSV_VARIADIC sh_sscanf,             2, shv_sscanf
SYSV_VARIADIC sh_fscanf,             2, shv_fscanf
SYSV_VARIADIC sh_syslog,             2, shv_syslog
SYSV_VARIADIC sh_swprintf,           3, shv_swprintf
SYSV_VARIADIC sh___android_log_print, 3, shv_android_log_print

// JNI variadic calls: Call<T>Method(env, obj, mid, ...), CallStatic<T>Method(env, cls, mid, ...),
// CallNonvirtual<T>Method(env, obj, cls, mid, ...), NewObject(env, cls, mid, ...) -> the V forms in jni.c
.macro JNI_CALLS T
SYSV_VARIADIC jni_Call\T\()Method,           3, jni_Call\T\()MethodV
SYSV_VARIADIC jni_CallStatic\T\()Method,     3, jni_CallStatic\T\()MethodV
SYSV_VARIADIC jni_CallNonvirtual\T\()Method, 4, jni_CallNonvirtual\T\()MethodV
.endm
JNI_CALLS Object
JNI_CALLS Boolean
JNI_CALLS Byte
JNI_CALLS Char
JNI_CALLS Short
JNI_CALLS Int
JNI_CALLS Long
JNI_CALLS Float
JNI_CALLS Double
JNI_CALLS Void
SYSV_VARIADIC jni_NewObject, 3, jni_NewObjectV

// setjmp/longjmp with our own jmp_buf layout (bionic's jmp_buf is 11 longs: we use 8).
.globl sh_setjmp
.p2align 4
sh_setjmp:
    mov rax, [rsp]          // return address
    mov [rdi+0], rbx
    mov [rdi+8], rbp
    mov [rdi+16], r12
    mov [rdi+24], r13
    mov [rdi+32], r14
    mov [rdi+40], r15
    lea rdx, [rsp+8]
    mov [rdi+48], rdx       // rsp after return
    mov [rdi+56], rax
    xor eax, eax
    ret

.globl sh_longjmp
.p2align 4
sh_longjmp:
    mov eax, esi
    test eax, eax
    jnz 1f
    inc eax
1:
    mov rbx, [rdi+0]
    mov rbp, [rdi+8]
    mov r12, [rdi+16]
    mov r13, [rdi+24]
    mov r14, [rdi+32]
    mov r15, [rdi+40]
    mov rsp, [rdi+48]
    jmp qword ptr [rdi+56]

// ---- SysV -> Microsoft x64 call bridge (Vulkan). Per-function stubs load the real target into rax
// and jump here. Vulkan passes no structs by value, so every argument is one 8-byte slot: up to 16
// are forwarded (reading a few extra caller stack slots is harmless). rdi/rsi/xmm6-15 are callee-
// saved in the Microsoft ABI but scratch in SysV, so nothing extra needs saving.
.macro MS_BRIDGE name, floats
.globl \name
\name:
    push rbp
    mov rbp, rsp
    cmp byte ptr [rip + g_vk_trace], 0
    je 1f
    // --trace-vk: log the call first (vk_trace(target) is a Microsoft-ABI C function)
    push rax
    push rdi
    push rsi
    push rdx
    push rcx
    push r8
    push r9
    sub rsp, 88                  // 3 xmm (48) + 32 shadow + 8 pad: rsp stays 16-aligned
    movdqu [rsp + 32], xmm0
    movdqu [rsp + 48], xmm1
    movdqu [rsp + 64], xmm2
    mov rcx, rax
    mov rdx, [rbp + 8]           // return address in game code
    call vk_trace
    movdqu xmm0, [rsp + 32]
    movdqu xmm1, [rsp + 48]
    movdqu xmm2, [rsp + 64]
    add rsp, 88
    pop r9
    pop r8
    pop rcx
    pop rdx
    pop rsi
    pop rdi
    pop rax
1:
    sub rsp, 144                 // 32 shadow + 12 stack slots (args 5..16) + 2 locals; 16-byte aligned
    mov [rbp - 8], rax           // target, for the return trace
    mov [rsp + 32], r8           // arg 5
    mov [rsp + 40], r9           // arg 6
    .irp i, 0,1,2,3,4,5,6,7,8,9  // args 7..16 from the caller's stack
    mov r11, [rbp + 16 + 8 * \i]
    mov [rsp + 48 + 8 * \i], r11
    .endr
    mov r10, rax
    mov r9, rcx
    mov r8, rdx
    mov rdx, rsi
    mov rcx, rdi
.if \floats
    // (handle, float, float, float): SysV xmm0..2 -> Microsoft positional xmm1..3
    movaps xmm3, xmm2
    movaps xmm2, xmm1
    movaps xmm1, xmm0
.endif
    call r10
    cmp byte ptr [rip + g_vk_trace], 0
    je 2f
    mov [rbp - 16], rax
    mov rcx, [rbp - 8]
    mov rdx, rax
    call vk_trace_ret
    mov rax, [rbp - 16]
2:
    leave
    ret
.endm
MS_BRIDGE vk_bridge_int, 0
MS_BRIDGE vk_bridge_float, 1

// ---- Microsoft x64 -> SysV bridge, for callbacks the Vulkan driver calls into game code
// (debug messengers). Up to 8 integer arguments. rdi/rsi/xmm6-15 must survive for the Microsoft
// caller but are scratch in SysV, so they are saved here.
.globl vk_bridge_rev
vk_bridge_rev:
    push rbp
    mov rbp, rsp
    push rsi
    push rdi
    sub rsp, 176                 // 2 SysV stack args + xmm6..15
    .irp i, 6,7,8,9,10,11,12,13,14,15
    movdqu [rsp + 16 + 16 * (\i - 6)], xmm\i
    .endr
    mov r10, [rbp + 64]          // MS arg 7
    mov [rsp], r10
    mov r10, [rbp + 72]          // MS arg 8
    mov [rsp + 8], r10
    mov r10, rax
    mov rdi, rcx
    mov rsi, rdx
    mov rdx, r8
    mov rcx, r9
    mov r8, [rbp + 48]           // MS arg 5
    mov r9, [rbp + 56]           // MS arg 6
    call r10
    .irp i, 6,7,8,9,10,11,12,13,14,15
    movdqu xmm\i, [rsp + 16 + 16 * (\i - 6)]
    .endr
    add rsp, 176
    pop rdi
    pop rsi
    pop rbp
    ret
