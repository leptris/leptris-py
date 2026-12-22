/* armv7l manylinux2014 compatibility shim.

   pypa publishes no manylinux2014_armv7l image (the oldest armv7l
   manylinux image is manylinux_2_31, glibc 2.31). glibc 2.29
   re-versioned pow/log/exp to GLIBC_2.29, which fails the
   manylinux2014 (glibc 2.17) audit. Re-link those three libm calls
   to the pre-2.29 GLIBC_2.4 symbols — the versions a glibc 2.17
   toolchain binds — via ld --wrap (LEPTRIS_GLIBC217_MATH=1 in
   scripts/vendor_libleptris.sh). The engine's only >2.17 references
   on armv7l are these three symbols. */
extern double __leptris_pow_glibc24(double, double);
__asm__(".symver __leptris_pow_glibc24, pow@GLIBC_2.4");
double __wrap_pow(double x, double y) { return __leptris_pow_glibc24(x, y); }

extern double __leptris_log_glibc24(double);
__asm__(".symver __leptris_log_glibc24, log@GLIBC_2.4");
double __wrap_log(double x) { return __leptris_log_glibc24(x); }

extern double __leptris_exp_glibc24(double);
__asm__(".symver __leptris_exp_glibc24, exp@GLIBC_2.4");
double __wrap_exp(double x) { return __leptris_exp_glibc24(x); }
