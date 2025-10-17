def twoSum(nums: list[int], target: int) -> list[int]:
    # Create a dictionary to store numbers and their indices
    num_map = {} 

    # Iterate through the array with both index and value
    for i, num in enumerate(nums):
        # Calculate the complement needed to reach the target
        complement = target - num

        # Check if the complement is already in the dictionary
        if complement in num_map:
            # If found, return the index of the complement and the current index
            return [num_map[complement], i]
        
        # If the complement is not found, add the current number and its index to the dictionary
        num_map[num] = i

    # If no two sum solution is found (though problem constraints usually guarantee one)
    return [] 