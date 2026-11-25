.syntax unified
.cpu arm7tdmi
.section .boot,"ax"
.arm
.global start, after_arm, after_thumb
start:
    adr lr, after_arm
    ldr r3, =arm_fn
    bx r3
after_arm:
    adr lr, after_thumb
    ldr r3, =thumb_fn
    bx r3
after_thumb:
    b start
.ltorg

.section .higharm,"ax"
.arm
.global arm_fn
arm_fn:
    mov r0, #42
    bx lr
    .word 0
    .word 0

.section .highthumb,"ax"
.thumb
.global thumb_fn
.thumb_func
thumb_fn:
    movs r1, #77
    bx lr
