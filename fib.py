def fib(n):
    """生成斐波那契数列的前 n 项"""
    result = []
    a, b = 0, 1
    for _ in range(n):
        result.append(a)
        a, b = b, a + b
    return result


if __name__ == "__main__":
    n = 10
    sequence = fib(n)
    print(f"斐波那契数列前 {n} 项：")
    print(sequence)
