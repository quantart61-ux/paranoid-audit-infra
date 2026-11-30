#include <cstdlib>
#include <memory>
int renew(int x) { return x; }
const char* s = "new item";
/* new int */
void* p = ::operator new(8);
char buf[8]; int* q = new (buf) int(1);
auto u = std::make_unique<int>(1);
int* r = (int*)std::malloc(8);
