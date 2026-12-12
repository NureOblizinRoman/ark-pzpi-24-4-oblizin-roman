// Приклади до доповіді «Правила оформлення програмного коду мовою C++».
#include <cassert>
#include <cmath>
#include <iostream>
#include <vector>

namespace before {
// Форматування до застосування правил.
int total(int p,int n){return p*n;}
// Загальний приклад до поліпшення імен та оформлення.
int f(int x){return x*2;}
} // namespace before

namespace feeder {
// Іменована константа описує кількість годувань у навчальному прикладі.
constexpr int feedings_per_day = 2;

int total(int portion_grams, int portion_count) {
    return portion_grams * portion_count;
}

/// Обчислює добову масу корму для двох годувань.
/// @param portion_grams Маса однієї порції у грамах.
/// @return Добова маса у грамах.
/// @pre portion_grams у межах від 0 до 1000.
int daily_grams(int portion_grams) {
    return portion_grams * feedings_per_day;
}

/// @pre requested_grams у межах від 0 до 1000.
int controller_grams(double requested_grams) {
    // Контролер приймає лише цілі грами.
    return static_cast<int>(std::ceil(requested_grams));
}
} // namespace feeder

int main() {
    const int portion_grams = 40; // Arrange
    const int actual = feeder::daily_grams(portion_grams); // Act
    assert(actual == 80); // Assert

    const std::vector<int> portions{40, 60};
    assert(feeder::total(portions[0], 2) == 80);
    assert(feeder::controller_grams(40.2) == 41);
    assert(feeder::controller_grams(40.0) == 40);

    for (int grams = 0; grams <= 1000; ++grams) {
        assert(before::f(grams) == feeder::daily_grams(grams));
        assert(before::total(grams, 2) == feeder::total(grams, 2));
    }
    std::cout << "All code convention examples passed.\n";
}
