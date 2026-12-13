#include <cstddef>
#include <cstdint>
#include <limits>
#include <new>
#include <initializer_list>

int main() {
  for (std::size_t alignment : {16UL, 64UL, 4096UL}) {
    for (std::size_t offset = 0; offset < alignment; ++offset) {
      try {
        void* p = ::operator new(std::numeric_limits<std::size_t>::max() - offset,
                                 std::align_val_t(alignment));
        ::operator delete(p, std::align_val_t(alignment));
        return 1; // Overflow must never produce an undersized allocation.
      } catch (const std::bad_alloc&) {
      }
    }
    void* p = ::operator new(100, std::align_val_t(alignment));
    if (reinterpret_cast<std::uintptr_t>(p) % alignment != 0) return 2;
    ::operator delete(p, std::align_val_t(alignment));
  }
}
