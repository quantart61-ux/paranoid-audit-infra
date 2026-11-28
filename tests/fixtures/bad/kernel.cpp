#include <cstdlib>
double* make_buf(int n) { return (double*)malloc(n * sizeof(double)); }
int* make_int() { return new int(1); }
